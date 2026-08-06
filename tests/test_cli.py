from __future__ import annotations

from pathlib import Path

from noverlib.cli import main


def test_cli_new_check_vendor_and_pack(tmp_path: Path) -> None:
    project = tmp_path / "cli-project"

    assert main(("new", str(project), "--id", "cli_plugin", "--name", "CLI Plugin")) == 0
    assert main(("check", str(project))) == 0
    assert main(("vendor", str(project))) == 0
    assert main(("bundle", str(project))) == 0
    assert main(("pack", str(project))) == 0
    assert (project / "dist" / "cli_plugin-1.0.0.zip").is_file()
    assert (project / "dist" / "cli_plugin.py").is_file()


def test_cli_check_returns_nonzero_for_broken_project(tmp_path: Path) -> None:
    assert main(("check", str(tmp_path))) == 1
