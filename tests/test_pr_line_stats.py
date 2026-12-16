"""Tests for pr_line_stats.py, which turns a cloc diff report into the PR comment table."""

# Future modules
from __future__ import annotations

# Standard Python modules
import json
import re

# External modules
import pytest

# First party modules
import pr_line_stats

TEST_PATTERN = re.compile(pr_line_stats.DEFAULT_TEST_REGEX)
DOCS_PATTERN = re.compile(pr_line_stats.DEFAULT_DOCS_REGEX)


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
    assert "| **Total** | +2 | 0 | -5 | -3 |" in markdown


@pytest.mark.parametrize(
    ("text", "span"),
    [("a|b", "`a|b`"), ("a`b", "``a`b``"), ("a``b`", "``` a``b` ```")],
)
def test_code_span_fence(text: str, span: str) -> None:
    """Assert that a code span's fence is longer than any backtick run in its text, so the span cannot end early."""
    assert pr_line_stats.code_span(text) == span
