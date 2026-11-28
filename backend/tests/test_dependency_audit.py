"""Dependency audit config: pip-audit step in CI + Dependabot coverage.

Validates that the YAML configs added for IDEAS.md #8 are well-formed
and actually cover what they claim to cover:
- CI runs `pip-audit` against the pinned backend lock file;
- Dependabot watches pip (backend), npm (frontend + mobile) and
  github-actions, weekly;
- requirements.lock pins every package declared in requirements.txt,
  so the audit target matches the declared dependencies.

PyYAML is a declared backend dependency (see backend/requirements.txt),
so `import yaml` must work wherever this suite runs.
"""
import re
from pathlib import Path

import pytest
import yaml

from qa_reference import LAWYERAI_ROOT

CI_YML = LAWYERAI_ROOT / ".github" / "workflows" / "ci.yml"
DEPENDABOT_YML = LAWYERAI_ROOT / ".github" / "dependabot.yml"
REQUIREMENTS_TXT = LAWYERAI_ROOT / "backend" / "requirements.txt"
REQUIREMENTS_LOCK = LAWYERAI_ROOT / "backend" / "requirements.lock"

# Dependabot entries the repo must have: (ecosystem, directory).
EXPECTED_UPDATES = [
    ("pip", "/backend"),
    ("npm", "/frontend"),
    ("npm", "/mobile"),
    ("github-actions", "/"),
]


def _load_yaml(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _steps_text(job: dict) -> str:
    """All step names + run bodies of a CI job, joined for searching."""
    parts = []
    for step in job.get("steps", []):
        parts.append(str(step.get("name", "")))
        parts.append(str(step.get("run", "")))
        parts.append(str(step.get("uses", "")))
    return "\n".join(parts)


class TestCIPipAudit:
    def test_ci_workflow_is_valid_yaml(self):
        data = _load_yaml(CI_YML)
        assert isinstance(data, dict), "ci.yml must parse to a mapping"
        assert "jobs" in data, "ci.yml has no jobs"

    def test_ci_backend_job_runs_pip_audit_on_lock(self):
        data = _load_yaml(CI_YML)
        backend = data["jobs"].get("backend")
        assert backend is not None, "ci.yml has no backend job"
        text = _steps_text(backend)
        assert "pip-audit" in text, "backend job has no pip-audit step"
        assert "requirements.lock" in text, (
            "pip-audit must run against the pinned requirements.lock, "
            "not the loose requirements.txt")

    def test_ci_pip_audit_runs_before_tests(self):
        """Audit must fail the job before the suite runs, not after."""
        data = _load_yaml(CI_YML)
        steps = data["jobs"]["backend"]["steps"]
        audit_idx = next(
            i for i, s in enumerate(steps)
            if "pip-audit" in str(s.get("run", "")))
        test_idx = next(
            i for i, s in enumerate(steps)
            if "pytest" in str(s.get("run", "")))
        assert audit_idx < test_idx, "pip-audit step must precede pytest"

    def test_ci_audit_ignores_are_documented(self):
        """Every --ignore-vuln in the audit step must be named in a
        comment of ci.yml too, so a silent ignore cannot sneak in:
        the ID must appear at least twice in the raw file (flag +
        explanation with the affected package)."""
        raw = CI_YML.read_text(encoding="utf-8")
        data = _load_yaml(CI_YML)
        steps = data["jobs"]["backend"]["steps"]
        audit_run = next(
            str(s.get("run", "")) for s in steps
            if "pip-audit" in str(s.get("run", "")))
        ignored = re.findall(r"--ignore-vuln\s+(\S+)", audit_run)
        for vuln_id in ignored:
            assert raw.count(vuln_id) >= 2, (
                f"{vuln_id} is ignored by pip-audit but not explained "
                "in a ci.yml comment")


class TestDependabot:
    def test_dependabot_is_valid_yaml_with_version_2(self):
        data = _load_yaml(DEPENDABOT_YML)
        assert isinstance(data, dict), "dependabot.yml must parse to a mapping"
        assert data.get("version") == 2, "dependabot.yml version must be 2"
        assert isinstance(data.get("updates"), list), "no updates list"

    @pytest.mark.parametrize("ecosystem,directory", EXPECTED_UPDATES)
    def test_dependabot_covers_ecosystem(self, ecosystem, directory):
        data = _load_yaml(DEPENDABOT_YML)
        found = [
            u for u in data["updates"]
            if u.get("package-ecosystem") == ecosystem
            and u.get("directory") == directory
        ]
        assert found, (
            f"dependabot.yml has no {ecosystem} entry for {directory}")

    def test_dependabot_updates_are_weekly(self):
        data = _load_yaml(DEPENDABOT_YML)
        for update in data["updates"]:
            schedule = update.get("schedule") or {}
            assert schedule.get("interval") == "weekly", (
                f"{update.get('package-ecosystem')} {update.get('directory')}: "
                f"interval is {schedule.get('interval')!r}, expected 'weekly'")

    def test_dependabot_directories_exist_in_repo(self):
        data = _load_yaml(DEPENDABOT_YML)
        for update in data["updates"]:
            directory = update["directory"].lstrip("/")
            path = LAWYERAI_ROOT / directory if directory else LAWYERAI_ROOT
            assert path.is_dir(), (
                f"dependabot directory {update['directory']!r} "
                "does not exist in the repo")

    def test_dependabot_npm_dirs_have_package_json(self):
        data = _load_yaml(DEPENDABOT_YML)
        for update in data["updates"]:
            if update.get("package-ecosystem") != "npm":
                continue
            directory = update["directory"].lstrip("/")
            assert (LAWYERAI_ROOT / directory / "package.json").is_file(), (
                f"npm dependabot entry for {update['directory']!r} "
                "has no package.json there")


class TestRequirementsLock:
    def test_lock_pins_every_package(self):
        """Every lock line must be an exact pin: name==version."""
        pinned = re.compile(r"^[A-Za-z0-9_.\-]+==[^\s;]+$")
        bad = [
            line.strip() for line in
            REQUIREMENTS_LOCK.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
            and not pinned.match(line.strip())
        ]
        assert not bad, f"unpinned lines in requirements.lock: {bad}"

    def test_lock_covers_declared_requirements(self):
        """Each package in requirements.txt must have a pin in the lock,
        otherwise pip-audit would audit a different set than we install."""
        lock_names = {
            line.split("==")[0].strip().lower()
            for line in REQUIREMENTS_LOCK.read_text(encoding="utf-8").splitlines()
            if "==" in line
        }
        missing = []
        for line in REQUIREMENTS_TXT.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            name = re.split(r"[<>=!\s\[]", line)[0].lower()
            if name not in lock_names:
                missing.append(name)
        assert not missing, (
            f"declared in requirements.txt but not pinned in lock: {missing}")
