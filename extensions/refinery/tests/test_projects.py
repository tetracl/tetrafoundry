"""Acceptance and unit tests for tf-refinery projects (M2 A1, A2)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest
from refinery.registry import RegistryError, find_project, load_deployment, load_projects

from tests._helpers import tf_refinery_bin

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "projects"
INVALID_CASES = (
    ("duplicate_name", "twin-entry"),
    ("unknown_key", "extra-key"),
    ("malformed_repo", "bad-repo"),
    ("missing_role", "no-role"),
)


def _run(vault: Path, *args: str, home: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "REFINERY_MACHINE"}
    env["REFINERY_VAULT"] = str(vault)
    if home is not None:
        env["HOME"] = str(home)
    cmd = [tf_refinery_bin(), "projects", *args]
    return subprocess.run(cmd, capture_output=True, text=True, env=env, check=False)


def test_m2_projects_resolves_for_machine(tmp_path: Path) -> None:
    """A1: tf-refinery projects --machine laptop resolves paths for laptop."""
    vault, expected_path = FIXTURES_DIR / "valid", FIXTURES_DIR / "valid.laptop.expected.json"
    projects_md = (vault / "Refinery" / "Projects.md").read_text(encoding="utf-8")
    assert projects_md.index("server:") < projects_md.index("laptop:")

    fake_home = tmp_path / "home"
    fake_home.mkdir()
    proc = _run(vault, "--machine", "laptop", home=fake_home)
    assert proc.returncode == 0 and proc.stderr == "", proc.stderr
    payload = json.loads(proc.stdout)
    home_json = json.dumps(str(fake_home))[1:-1]
    expected = json.loads(expected_path.read_text(encoding="utf-8").replace("__HOME__", home_json))
    assert payload["schema"] == "refinery.projects/1" and payload == expected


def test_m2_projects_invalid_exits_2() -> None:
    """A2: tf-refinery projects exits 2 on invalid fixtures, missing machine, or unknown machine."""
    valid_vault = FIXTURES_DIR / "valid"
    valid_deploy = (valid_vault / "Refinery" / "Deployment.md").read_bytes()
    for case, entry_name in INVALID_CASES:
        vault = FIXTURES_DIR / "invalid" / case
        assert (vault / "Refinery" / "Deployment.md").read_bytes() == valid_deploy
        proc = _run(vault, "--machine", "laptop")
        assert proc.returncode == 2 and proc.stdout == "" and entry_name in proc.stderr.lower()

    for cli_args, token in (((), "machine"), (("--machine", "nosuch-machine"), "nosuch-machine")):
        proc = _run(valid_vault, *cli_args)
        assert proc.returncode == 2 and proc.stdout == "" and token in proc.stderr.lower()


_MINIMAL_DEPLOY = (
    "```yaml\naudience: Collaborators\nmachines:\n  laptop:\n    jobs: [ingest]\n```\n"
)


def _make_vault(root: Path, *, projects_md: str, deployment_md: str | None = None) -> Path:
    ref = root / "Refinery"
    ref.mkdir(parents=True, exist_ok=True)
    (ref / "Projects.md").write_text(projects_md, encoding="utf-8")
    if deployment_md is not None:
        (ref / "Deployment.md").write_text(deployment_md, encoding="utf-8")
    return root


def _run_env(env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [tf_refinery_bin(), "projects", *args], capture_output=True, text=True, env=env, check=False
    )


def test_env_machine_precedence_and_missing_vault(tmp_path: Path) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    base = {k: v for k, v in os.environ.items() if k not in {"REFINERY_VAULT", "REFINERY_MACHINE"}}

    no_vault = _run_env(base, "--machine", "laptop")
    assert no_vault.returncode == 2 and no_vault.stdout == ""
    assert "refinery_vault" in no_vault.stderr.lower()

    env = {
        **base,
        "REFINERY_VAULT": str(FIXTURES_DIR / "valid"),
        "REFINERY_MACHINE": "server",
        "HOME": str(fake_home),
    }
    proc_env = _run_env(env)
    assert proc_env.returncode == 0 and proc_env.stderr == ""
    data = json.loads(proc_env.stdout)
    assert data["machine"] == "server"
    assert data["projects"][0]["path"] == str(fake_home / "src" / "example")
    assert data["projects"][0]["runs"] == [str(fake_home / "server-runs" / "example")]
    assert data["projects"][1]["path"] == str(fake_home / "src" / "sample-lib")

    proc_flag = _run_env(env, "--machine", "laptop")
    assert proc_flag.returncode == 0 and json.loads(proc_flag.stdout)["machine"] == "laptop"

    proc_empty = _run_env(env, "--machine", "")
    assert proc_empty.returncode == 2 and proc_empty.stdout == ""
    assert "machine" in proc_empty.stderr.lower()


def test_defaults_empty_list_and_tilde_fence(tmp_path: Path) -> None:
    vault = _make_vault(
        tmp_path / "min",
        deployment_md=_MINIMAL_DEPLOY,
        projects_md="```yaml\n- name: bare-proj\n  repo: owner/bare\n  role: follower\n```\n",
    )
    assert load_projects(vault, machine="laptop") == {
        "schema": "refinery.projects/1",
        "machine": "laptop",
        "projects": [
            {
                "name": "bare-proj",
                "repo": "owner/bare",
                "path": None,
                "key_metrics": [],
                "runs": [],
                "role": "follower",
                "site": "off",
                "digest": True,
                "github_writes": "none",
            }
        ],
    }

    empty_vault = _make_vault(
        tmp_path / "empty", deployment_md=_MINIMAL_DEPLOY, projects_md="~~~yaml\n[]\n~~~\n"
    )
    assert load_projects(empty_vault, machine="laptop")["projects"] == []


@pytest.mark.parametrize(
    ("yaml_entry", "token"),
    [
        ("name: Bad_Name\n  repo: owner/x\n  role: maintainer", "bad_name"),
        ('name: "example\\n"\n  repo: owner/x\n  role: maintainer', "example"),
        ('name: ok-name\n  repo: "owner/x\\n"\n  role: maintainer', "ok-name"),
        ("name: ok-name\n  repo: https://github.com/owner/x\n  role: maintainer", "ok-name"),
        ("name: ok-name\n  repo: owner/a/b\n  role: maintainer", "ok-name"),
        ("name: ok-name\n  repo: -owner/repo\n  role: maintainer", "ok-name"),
        ("name: ok-name\n  repo: owner/..\n  role: maintainer", "ok-name"),
        ("name: ok-name\n  repo: owner/x\n  role: observer", "ok-name"),
        ("name: ok-name\n  repo: owner/x\n  role: maintainer\n  site: false", "ok-name"),
        ("name: ok-name\n  repo: owner/x\n  role: maintainer\n  site: public", "ok-name"),
        ("name: ok-name\n  repo: owner/x\n  role: maintainer\n  digest: yes", "ok-name"),
        ("name: ok-name\n  repo: owner/x\n  role: maintainer\n  digest: off", "ok-name"),
        ("name: ok-name\n  repo: owner/x\n  role: maintainer\n  digest: 1", "ok-name"),
        ("name: ok-name\n  repo: owner/x\n  role: maintainer\n  github_writes: all", "ok-name"),
        ("name: ok-name\n  repo: owner/x\n  role: maintainer\n  path: ~/bare", "ok-name"),
        ("name: ok-name\n  repo: owner/x\n  role: maintainer\n  path:\n    laptpo: ~/x", "laptpo"),
        (
            "name: ok-name\n  repo: owner/x\n  role: maintainer\n  path:\n    laptop: rel/dir",
            "absolute",
        ),
        ("name: ok-name\n  repo: owner/x\n  role: maintainer\n  runs:\n    laptop: ~/x", "ok-name"),
        ("name: ok-name\n  repo: owner/x\n  role: maintainer\n  key_metrics: time_s", "ok-name"),
        ("name: ok-name\n  repo: owner/x\n  role: maintainer\n  true: 1", "ok-name"),
        ("name: dup-key\n  repo: owner/x\n  role: maintainer\n  role: follower", "duplicate"),
        ("name: !!python/object/apply:os.system ['echo']\n  repo: o/r\n  role: follower", "yaml"),
        (
            "name: bad-ts\n  repo: o/r\n  role: follower\n  key_metrics: [!!timestamp 2026-13-01]",
            "yaml",
        ),
    ],
)
def test_project_validation_and_yaml_safety(tmp_path: Path, yaml_entry: str, token: str) -> None:
    vault = _make_vault(
        tmp_path, deployment_md=_MINIMAL_DEPLOY, projects_md=f"```yaml\n- {yaml_entry}\n```\n"
    )
    with pytest.raises(RegistryError) as exc_info:
        load_projects(vault, machine="laptop")
    assert token in str(exc_info.value).lower()


def test_numeric_date_names_and_yaml_merge_overrides(tmp_path: Path) -> None:
    deploy = (
        "```yaml\naudience: 2026-02-30\nmachines:\n  2026-12-10:\n    jobs: [ingest]\n  01: {}\n"
        "```\n"
    )
    projects = (
        "```yaml\n"
        "- &base\n"
        "  name: 12345\n"
        "  repo: owner/12345\n"
        "  path:\n"
        "    2026-12-10: ~/p/12345\n"
        "  key_metrics: [2026-13-01]\n"
        "  role: follower\n"
        "- <<: *base\n"
        "  name: 2026-12-10\n"
        "  repo: owner/dated\n"
        "```\n"
    )
    vault = _make_vault(tmp_path, deployment_md=deploy, projects_md=projects)
    res = load_projects(vault, machine="2026-12-10")
    assert [p["name"] for p in res["projects"]] == ["12345", "2026-12-10"]
    assert res["projects"][0]["key_metrics"] == ["2026-13-01"]
    assert res["projects"][1]["role"] == "follower"


def test_markdown_fence_extraction(tmp_path: Path) -> None:
    md_with_noise = (
        "<!--\n```yaml\n- name: commented\n```\n-->\n"
        "````markdown\n```yaml\n- name: nested\n```\n````\n"
        "```text\nignore\n```\n"
        "```yaml\n- name: real-proj\n  repo: owner/real\n  role: maintainer\n```\n"
    )
    vault = _make_vault(tmp_path / "ok", deployment_md=_MINIMAL_DEPLOY, projects_md=md_with_noise)
    assert [p["name"] for p in load_projects(vault, machine="laptop")["projects"]] == ["real-proj"]

    for name, bad_md, pattern in (
        ("none", "# Projects\nNo yaml block.\n", "found 0"),
        ("two", "```yaml\n[]\n```\n```yaml\n[]\n```\n", "found 2"),
        (
            "unclosed",
            "```yaml\n- name: unclosed\n  repo: owner/u\n  role: maintainer\n",
            "unclosed",
        ),
    ):
        bad = _make_vault(tmp_path / name, deployment_md=_MINIMAL_DEPLOY, projects_md=bad_md)
        with pytest.raises(RegistryError, match=pattern):
            load_projects(bad, machine="laptop")


def test_null_optional_keys_accepted(tmp_path: Path) -> None:
    deploy = (
        "```yaml\naudience: Readers\ntimezone: ~\nmachines:\n  laptop:\npublish:\nschedule:\n```\n"
    )
    projects = (
        "```yaml\n- name: null-opts\n  repo: owner/n\n  path:\n  runs:\n"
        "  key_metrics:\n  role: follower\n```\n"
    )
    vault = _make_vault(tmp_path, deployment_md=deploy, projects_md=projects)
    res = load_projects(vault, machine="laptop")
    assert res["projects"][0]["path"] is None
    assert res["projects"][0]["runs"] == []
    assert res["projects"][0]["key_metrics"] == []


def test_deployment_validation_and_find_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    deploy = load_deployment(FIXTURES_DIR / "valid")
    assert deploy["audience"] == "PhD students and collaborators"
    assert set(deploy["machines"]) == {"laptop", "server"}

    for idx, body in enumerate(
        (
            "machines:\n  laptop: {}\n",
            "audience: Readers\n",
            "audience: Readers\nmachines:\n  Bad_Name: {}\n",
            "audience: Readers\nmachines:\n  laptop:\n    jobs: [bogus]\n",
            "audience: Readers\nmachines:\n  laptop: {}\nextra: 1\n",
            "audience: Readers\nmachines:\n  laptop: {}\nschedule:\n  ingest: '0 7 * * *'\n",
            "audience: Readers\nmachines:\n  laptop: {}\n  laptop: {}\n",
        )
    ):
        v = _make_vault(
            tmp_path / f"d_{idx}", deployment_md=f"```yaml\n{body}```\n", projects_md=""
        )
        with pytest.raises(RegistryError):
            load_deployment(v)

    monkeypatch.delenv("REFINERY_MACHINE", raising=False)
    no_deploy = _make_vault(
        tmp_path / "find",
        projects_md=(
            "```yaml\n- name: example\n  repo: owner/example\n"
            "  path:\n    laptop: ~/p\n  role: maintainer\n```\n"
        ),
    )
    entry = find_project(no_deploy, "example")
    assert entry["repo"] == "owner/example" and entry["path"] == {"laptop": "~/p"}
    with pytest.raises(RegistryError, match="missing-proj"):
        find_project(no_deploy, "missing-proj")


def test_cli_utf8_bom_and_c_locale(tmp_path: Path) -> None:
    ref = tmp_path / "vault" / "Refinery"
    ref.mkdir(parents=True)
    dep = '```yaml\naudience: "Étudiants — PhD"\nmachines:\n  laptop: {}\n```\n'
    prj = "```yaml\n- name: example\n  repo: owner/example\n  role: maintainer\n```\n"
    (ref / "Deployment.md").write_bytes(b"\xef\xbb\xbf" + dep.encode("utf-8"))
    (ref / "Projects.md").write_bytes(b"\xef\xbb\xbf" + prj.encode("utf-8"))
    env = {
        **{k: v for k, v in os.environ.items() if k != "REFINERY_MACHINE"},
        "REFINERY_VAULT": str(tmp_path / "vault"),
        "LC_ALL": "C",
        "LANG": "C",
        "PYTHONUTF8": "0",
    }
    proc = _run_env(env, "--machine", "laptop")
    assert proc.returncode == 0 and proc.stderr == "" and proc.stdout.isascii()
    assert json.loads(proc.stdout)["projects"][0]["name"] == "example"
