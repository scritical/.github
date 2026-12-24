"""Tests for the Docker Hub login of the docker-setup action."""

# Future modules
from __future__ import annotations

# Standard Python modules
import os
import subprocess
from typing import Any

# External modules
from helpers import REPO_ROOT
import pytest
import yaml


def load_yaml(relative_path: str) -> dict[str, Any]:
    return yaml.safe_load((REPO_ROOT / ".github" / relative_path).read_text())


@pytest.mark.parametrize("workflow", ["build", "build-docs", "build-gpu", "clang_tidy", "mypy"])
def test_docker_setup_calls_pass_the_oidc_variables(workflow: str) -> None:
    calls = [
        step["with"]
        for job in load_yaml(f"workflows/{workflow}.yaml")["jobs"].values()
        for step in job["steps"]
        if "/actions/docker-setup@" in step.get("uses", "")
    ]
    assert calls
    for inputs in calls:
        assert inputs["DOCKERHUB_ORGANIZATION"] == "${{ vars.DOCKERHUB_ORGANIZATION }}"
        assert inputs["DOCKERHUB_OIDC_CONNECTIONID"] == "${{ vars.DOCKERHUB_OIDC_CONNECTIONID }}"


@pytest.mark.parametrize(
    ("request_url", "organization", "message"),
    [
        ("", "scritical", "does not grant 'id-token: write'"),
        ("https://token.example", "", "DOCKERHUB_ORGANIZATION is empty"),
        ("https://token.example", "scritical", None),
    ],
    ids=["no-permission", "no-organization", "complete"],
)
def test_incomplete_oidc_setup_is_reported(request_url: str, organization: str, message: str | None) -> None:
    steps = load_yaml("actions/docker-setup/action.yaml")["runs"]["steps"]
    names = [step.get("name") for step in steps]
    check = steps[names.index("Check the OIDC login inputs")]
    env = {
        "PATH": os.environ["PATH"],
        "ACTIONS_ID_TOKEN_REQUEST_URL": request_url,
        "DOCKERHUB_ORGANIZATION": organization,
    }
    result = subprocess.run(["bash", "-e", "-c", check["run"]], env=env, capture_output=True, text=True, check=False)
    assert result.returncode == (0 if message is None else 1)
    assert (message or "") in result.stdout
    assert check["if"] == "inputs.DOCKERHUB_OIDC_CONNECTIONID != ''"
    assert names.index("Check the OIDC login inputs") < names.index("Login to Docker Hub with OIDC")


@pytest.mark.parametrize(
    ("condition", "login_steps"),
    [
        ("inputs.DOCKERHUB_OIDC_CONNECTIONID != ''", ["docker/login-action"]),
        ("inputs.DOCKERHUB_OIDC_CONNECTIONID == ''", ["bitwarden/sm-action", "docker/login-action"]),
    ],
    ids=["oidc", "bitwarden"],
)
def test_the_connection_id_selects_one_login(condition: str, login_steps: list[str]) -> None:
    steps = load_yaml("actions/docker-setup/action.yaml")["runs"]["steps"]
    running = [
        step["uses"].split("@")[0]
        for step in steps
        if step.get("uses", "").startswith(("docker/login-action@", "bitwarden/sm-action@"))
        and step.get("if", condition) == condition
    ]
    assert running == login_steps


def test_the_oidc_login_has_no_password() -> None:
    steps = load_yaml("actions/docker-setup/action.yaml")["runs"]["steps"]
    (login,) = [step for step in steps if step.get("name") == "Login to Docker Hub with OIDC"]
    assert login["env"]["DOCKERHUB_OIDC_CONNECTIONID"] == "${{ inputs.DOCKERHUB_OIDC_CONNECTIONID }}"
    assert login["with"]["username"] == "${{ inputs.DOCKERHUB_ORGANIZATION }}"
    assert "password" not in login["with"]


def test_the_login_method_is_reported_before_the_login() -> None:
    steps = load_yaml("actions/docker-setup/action.yaml")["runs"]["steps"]
    names = [step.get("name") for step in steps]
    report = steps[names.index("Report the Docker Hub login method")]
    assert "if" not in report
    assert report["env"] == {"LOGIN_METHOD": "${{ inputs.DOCKERHUB_OIDC_CONNECTIONID != '' && 'OIDC' || 'Bitwarden' }}"}
    assert report["run"].startswith('echo "::notice title=Docker Hub login::')
    assert "$LOGIN_METHOD" in report["run"]
    assert names.index("Report the Docker Hub login method") < names.index("Login to Docker Hub with OIDC")
