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


def docker_setup_calls() -> list[tuple[str, dict[str, str]]]:
    """Return the workflow and job name of every docker-setup call, with the inputs of the call."""
    return [
        (f"{path.stem}-{job_name}", step["with"])
        for path in sorted((REPO_ROOT / ".github" / "workflows").glob("*.y*ml"))
        for job_name, job in yaml.safe_load(path.read_text())["jobs"].items()
        for step in job.get("steps", [])
        if "/actions/docker-setup@" in step.get("uses", "")
    ]


def test_docker_setup_calls_are_found() -> None:
    assert docker_setup_calls()


@pytest.mark.parametrize(
    "inputs",
    [inputs for _, inputs in docker_setup_calls()],
    ids=[caller for caller, _ in docker_setup_calls()],
)
def test_docker_setup_calls_pass_the_oidc_variables(inputs: dict[str, str]) -> None:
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
    assert check["env"] == {"DOCKERHUB_ORGANIZATION": "${{ inputs.DOCKERHUB_ORGANIZATION }}"}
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
