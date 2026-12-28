"""Tests for pr_line_stats.py, which turns a cloc diff report into the PR comment table."""

# Future modules
from __future__ import annotations

# Standard Python modules
import json
import pathlib
import re
import shutil
import subprocess
import sys

# External modules
import pytest

# First party modules
import pr_line_stats

TEST_PATTERN = re.compile(pr_line_stats.DEFAULT_TEST_REGEX)
DOCS_PATTERN = re.compile(pr_line_stats.DEFAULT_DOCS_REGEX)
SCRIPT = pathlib.Path(pr_line_stats.__file__)
needs_cloc = pytest.mark.skipif(shutil.which("cloc") is None, reason="cloc is not installed")


def git(repo: pathlib.Path, *args: str) -> str:
    """Run git in *repo* with a fixed identity and return its stdout."""
    command = ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args]
    return subprocess.run(command, cwd=repo, stdout=subprocess.PIPE, text=True, check=True).stdout.strip()


def commit_file(repo: pathlib.Path, path: str, text: str) -> str:
    """Write *text* to *path* in *repo*, commit it and return the new commit's SHA."""
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(text)
    git(repo, "add", path)
    git(repo, "commit", "-q", "-m", path)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def diverged_repo(tmp_path: pathlib.Path) -> dict[str, str]:
    """Make a repository where a feature branch adds a test file and main later adds a source file."""
    git(tmp_path, "init", "-q", "-b", "main")
    root = commit_file(tmp_path, "src/a.py", "x = 1\n")
    git(tmp_path, "checkout", "-q", "-b", "feature")
    feature = commit_file(tmp_path, "tests/test_a.py", "def test_x():\n    assert True\n")
    git(tmp_path, "checkout", "-q", "main")
    main = commit_file(tmp_path, "src/b.py", "y = 2\nz = 3\n")
    return {"repo": str(tmp_path), "root": root, "feature": feature, "main": main}


def table_cells(markdown: str) -> dict[str, list[str]]:
    """Return the stripped cells of each table row of *markdown*, keyed by the row's label."""
    rows = [line.strip("|").split("|") for line in markdown.splitlines() if line.startswith("|")]
    return {cells[0].strip(): [cell.strip() for cell in cells[1:]] for cells in rows}


def run_script(repo: str, base: str, head: str) -> str:
    """Run pr_line_stats.py in *repo* the way the workflow does and return the Markdown it prints."""
    command = [sys.executable, str(SCRIPT), "--base", base, "--head", head]
    return subprocess.run(command, cwd=repo, stdout=subprocess.PIPE, text=True, check=True).stdout


@needs_cloc
def test_counts_from_merge_base(diverged_repo: dict[str, str]) -> None:
    """
    Given a feature branch and a main branch that both moved on after the branch point,
    when the script counts the feature branch against main,
    then only the feature branch's lines are counted, and the footnote names the merge base.
    """
    markdown = run_script(diverged_repo["repo"], diverged_repo["main"], diverged_repo["feature"])
    rows = table_cells(markdown)
    assert rows["Test code"] == ["+2", "0", "-0", "+2"]
    assert rows["Source code"] == ["+0", "0", "-0", "+0"]
    assert f"from `{diverged_repo['root'][:10]}` (merge base)" in markdown


def test_no_changes(diverged_repo: dict[str, str]) -> None:
    """Assert that a head that is already in the base branch gives a table of zeros without running cloc."""
    markdown = run_script(diverged_repo["repo"], diverged_repo["main"], diverged_repo["root"])
    assert table_cells(markdown)["**Total**"] == ["+0", "0", "-0", "+0"]


@pytest.mark.parametrize(
    ("path", "group"),
    [
        ("src/solver.py", "source"),
        ("tests/test_solver.py", "test"),
        ("pkg/test/helpers.py", "test"),
        ("reg_tests/run.py", "test"),
        ("test_solver.py", "test"),
        ("src/solver_test.cpp", "test"),
        ("src/contest.py", "source"),
        ("doc/index.rst", "docs"),
        ("docs/conf.py", "docs"),
        ("README.md", "docs"),
        ("doc/examples/test_plate.py", "docs"),
    ],
)
def test_default_classification(path: str, group: str) -> None:
    """Assert that the default patterns sort paths into source, test and docs files, with docs winning over tests."""
    assert pr_line_stats.classify_path(path, TEST_PATTERN, DOCS_PATTERN) == group


@pytest.mark.parametrize("text", ["", "\n", "Nothing to count.\n", "{}"])
def test_empty_report(text: str) -> None:
    """Assert that cloc output for a diff with nothing to count parses as an empty report."""
    assert pr_line_stats.parse_report(text) == {}


def test_unexpected_report_raises() -> None:
    """Assert that cloc output that is neither JSON nor an empty-diff message raises instead of counting as no changes."""
    with pytest.raises(json.JSONDecodeError):
        pr_line_stats.parse_report('Warning: something\n{"added": {}}')


def test_tally_rows() -> None:
    """
    Given a cloc report with changes to source, test and docs files,
    when the changes are tallied,
    then each count lands in its row and column, and the Docs row holds both the code and comment lines of docs files.
    """
    report = {
        "header": {"cloc_version": "2.12"},
        "added": {"src/a.py": {"code": 5, "comment": 2, "blank": 9}, "doc/a.rst": {"code": 3, "comment": 4}},
        "modified": {"tests/test_a.py": {"code": 1, "comment": 0}},
        "removed": {"src/b.py": {"code": 7, "comment": 1}},
        "same": {"src/c.py": {"code": 100, "comment": 100}},
    }
    tally = pr_line_stats.tally_changes(report, TEST_PATTERN, DOCS_PATTERN)
    assert tally["Source code"] == {"added": 5, "modified": 0, "removed": 7}
    assert tally["Source comments"] == {"added": 2, "modified": 0, "removed": 1}
    assert tally["Test code"] == {"added": 0, "modified": 1, "removed": 0}
    assert tally["Test comments"] == {"added": 0, "modified": 0, "removed": 0}
    assert tally["Docs"] == {"added": 7, "modified": 0, "removed": 0}


def test_total_row() -> None:
    """Assert that the rendered table ends with a total row that sums every row and signs the net change."""
    report = {
        "added": {"src/a.py": {"code": 2, "comment": 0}},
        "removed": {"tests/test_a.py": {"code": 5, "comment": 0}},
    }
    tally = pr_line_stats.tally_changes(report, TEST_PATTERN, DOCS_PATTERN)
    markdown = pr_line_stats.render_markdown(tally, "a" * 40, "b" * 40, "t", "d")
    assert table_cells(markdown)["**Total**"] == ["+2", "0", "-5", "-3"]


def test_table_columns_aligned() -> None:
    """Assert that every line of the rendered table has its column separators at the same positions."""
    report = {"added": {"src/a.py": {"code": 12345, "comment": 7}}, "removed": {"doc/a.md": {"code": 3, "comment": 0}}}
    tally = pr_line_stats.tally_changes(report, TEST_PATTERN, DOCS_PATTERN)
    markdown = pr_line_stats.render_markdown(tally, "a" * 40, "b" * 40, "t", "d")
    table = [line for line in markdown.splitlines() if line.startswith("|")]
    separator_positions = {tuple(match.start() for match in re.finditer(r"\|", line)) for line in table}
    assert len(separator_positions) == 1


@pytest.mark.parametrize(
    ("text", "span"),
    [("a|b", "`a|b`"), ("a`b", "``a`b``"), ("a``b`", "``` a``b` ```")],
)
def test_code_span_fence(text: str, span: str) -> None:
    """Assert that a code span's fence is longer than any backtick run in its text, so the span cannot end early."""
    assert pr_line_stats.code_span(text) == span
