"""Prevent public version/changelog/README/package metadata drift."""
from pathlib import Path
import tomllib

import ta1

ROOT = Path(__file__).resolve().parents[1]


def test_version_is_consistent_across_package_metadata_changelog_and_readme():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project_version = pyproject["project"]["version"]
    assert ta1.__version__ == project_version
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## {project_version} —" in changelog
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"**Public version:** {project_version}" in readme
    qc = (ROOT / "QC-REPORT.md").read_text(encoding="utf-8")
    assert qc.startswith(f"# Release QC Report — TA-1 AEGIS‑7 v{project_version}")
