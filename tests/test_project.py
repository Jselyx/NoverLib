from __future__ import annotations

import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from noverlib.errors import ConfigError
from noverlib.project import (
    bundle_project,
    check_project,
    create_project,
    pack_project,
    vendor_project,
)


def test_create_and_check_beginner_project(tmp_path: Path) -> None:
    project = create_project(
        tmp_path / "hello",
        plugin_id="hello_world",
        name="Hello World",
        author="Tester",
    )

    report = check_project(project.root)
    source = project.entry.read_text(encoding="utf-8")
    assert report.ok
    assert report.metadata["__id__"] == "hello_world"
    assert '__author__ = "Tester"' in source
    assert "class HelloWorldPlugin(NoverPlugin):" in source


def test_check_rejects_dynamic_metadata_without_importing_plugin(tmp_path: Path) -> None:
    project = create_project(tmp_path / "bad", plugin_id="bad_plugin", name="Bad")
    source = project.entry.read_text(encoding="utf-8")
    project.entry.write_text(
        source.replace('__id__ = "bad_plugin"', '__id__ = "bad_" + "plugin"'),
        encoding="utf-8",
    )

    report = check_project(project.root)

    assert report.ok is False
    assert {issue.code for issue in report.errors} >= {"METADATA_DYNAMIC", "ID_MISMATCH"}


def test_vendor_and_pack_include_runtime_without_bytecode(tmp_path: Path) -> None:
    project = create_project(tmp_path / "packed", plugin_id="packed_plugin", name="Packed")

    vendor = vendor_project(project.root)
    archive = pack_project(project.root)

    assert (vendor / "__init__.py").is_file()
    with zipfile.ZipFile(archive) as zip_file:
        names = zip_file.namelist()
        assert "packed_plugin.py" in names
        assert "_vendor/noverlib/__init__.py" in names
        assert not any("__pycache__" in name or name.endswith(".pyc") for name in names)


def test_project_paths_cannot_escape_root(tmp_path: Path) -> None:
    project = create_project(tmp_path / "safe", plugin_id="safe_plugin", name="Safe")
    config = project.config_file.read_text(encoding="utf-8")
    project.config_file.write_text(
        config.replace('entry = "safe_plugin.py"', 'entry = "../outside.py"'),
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match="inside the project"):
        check_project(project.root)


def test_create_refuses_non_empty_target(tmp_path: Path) -> None:
    target = tmp_path / "existing"
    target.mkdir()
    (target / "mine.txt").write_text("do not touch", encoding="utf-8")

    with pytest.raises(ConfigError, match="not empty"):
        create_project(target, plugin_id="safe_plugin", name="Safe")

    assert (target / "mine.txt").read_text(encoding="utf-8") == "do not touch"


def test_single_file_bundle_runs_without_installed_noverlib(tmp_path: Path) -> None:
    project = create_project(tmp_path / "single", plugin_id="single_plugin", name="Single")

    bundled = bundle_project(project.root)
    first = bundled.read_bytes()
    second = bundle_project(project.root).read_bytes()
    result = subprocess.run(
        [sys.executable, "-I", str(bundled)],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )

    assert first == second
    assert result.returncode == 0, result.stderr
    assert b"single-file runtime" in first


def test_tracked_android_smoke_project_passes_static_check() -> None:
    smoke = Path(__file__).parents[1] / "smoke"

    report = check_project(smoke)

    assert report.ok, report.errors
