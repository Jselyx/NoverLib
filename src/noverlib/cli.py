"""Command-line project and device workflow for NoverLib plugins."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from noverlib._version import __version__
from noverlib.dev_server import DevServerClient, forward_adb_port
from noverlib.errors import NoverError
from noverlib.project import (
    bundle_project,
    check_project,
    create_project,
    load_project,
    pack_project,
    vendor_project,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="nover", description="NoverLib plugin toolkit")
    parser.add_argument("--version", action="version", version=f"NoverLib {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    new = commands.add_parser("new", help="create a beginner plugin project")
    new.add_argument("path")
    new.add_argument("--id", dest="plugin_id")
    new.add_argument("--name")
    new.add_argument("--author", default="Your Name")

    check = commands.add_parser("check", help="validate config, metadata and plugin class")
    check.add_argument("path", nargs="?", default=".")

    vendor = commands.add_parser("vendor", help="copy NoverLib into _vendor")
    vendor.add_argument("path", nargs="?", default=".")

    pack = commands.add_parser("pack", help="create a deterministic deployment archive")
    pack.add_argument("path", nargs="?", default=".")
    pack.add_argument("--no-vendor", action="store_true")

    bundle = commands.add_parser("bundle", help="build one plugin file with NoverLib embedded")
    bundle.add_argument("path", nargs="?", default=".")

    doctor = commands.add_parser("doctor", help="check project, ADB and connected devices")
    doctor.add_argument("path", nargs="?", default=".")
    doctor.add_argument("--adb")

    dev = commands.add_parser("dev", help="talk to the ExteraGram development server")
    dev.add_argument(
        "action",
        choices=("ping", "list", "write", "reload", "enable", "disable", "remove"),
    )
    dev.add_argument("path", nargs="?", default=".")
    dev.add_argument("--plugin-id")
    dev.add_argument("--host", default="127.0.0.1")
    dev.add_argument("--port", type=int, default=42690)
    dev.add_argument("--timeout", type=float, default=5.0)
    dev.add_argument("--adb")
    dev.add_argument("--serial")
    dev.add_argument("--no-forward", action="store_true")
    dev.add_argument("--reload", action="store_true", help="reload after write")
    dev.add_argument("--raw", action="store_true", help="write entry without embedded NoverLib")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return _run(args)
    except (NoverError, OSError, UnicodeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


def _run(args: argparse.Namespace) -> int:
    if args.command == "new":
        path = Path(args.path)
        plugin_id = args.plugin_id or _guess_id(path.name)
        name = args.name or _guess_name(plugin_id)
        project = create_project(
            path,
            plugin_id=plugin_id,
            name=name,
            author=args.author,
        )
        print(f"created {project.plugin_id} in {project.root}")
        print(f"next: cd {project.root} && nover check")
        return 0
    if args.command == "check":
        report = check_project(args.path)
        for issue in report.issues:
            location = f":{issue.line}" if issue.line is not None else ""
            print(f"{issue.level} {issue.code}{location}: {issue.message}")
        if report.ok:
            print(f"ok: {report.project.plugin_id} passed project checks")
            return 0
        print(f"failed: {len(report.errors)} error(s)", file=sys.stderr)
        return 1
    if args.command == "vendor":
        target = vendor_project(args.path)
        print(f"vendored NoverLib {__version__} to {target}")
        return 0
    if args.command == "pack":
        archive = pack_project(args.path, vendor=not args.no_vendor)
        print(f"packed {archive}")
        return 0
    if args.command == "bundle":
        output = bundle_project(args.path)
        print(f"bundled {output}")
        return 0
    if args.command == "doctor":
        return _doctor(args)
    if args.command == "dev":
        return _dev(args)
    raise AssertionError(f"unhandled command: {args.command}")


def _doctor(args: argparse.Namespace) -> int:
    failures = 0
    print(f"python: {sys.version.split()[0]}")
    print(f"noverlib: {__version__}")
    try:
        report = check_project(args.path)
    except NoverError as error:
        print(f"project: unavailable ({error})")
    else:
        state = "ok" if report.ok else f"failed ({len(report.errors)} errors)"
        print(f"project: {state} ({report.project.plugin_id})")
        failures += int(not report.ok)
    adb = _find_adb(args.adb)
    if adb is None:
        print("adb: not found")
        return 1
    print(f"adb: {adb}")
    devices = _adb_devices(adb)
    if not devices:
        print("devices: none")
        return 1
    for serial, state, details in devices:
        print(f"device: {serial} {state}{(' ' + details) if details else ''}")
        failures += int(state != "device")
    return int(failures > 0)


def _dev(args: argparse.Namespace) -> int:
    if not args.no_forward:
        adb = _find_adb(args.adb)
        if adb is None:
            raise OSError("adb not found; pass --adb or set NOVER_ADB")
        forward_adb_port(adb, local_port=args.port, remote_port=42690, serial=args.serial)
    project = None
    if args.action == "write" or (
        args.action in {"reload", "enable", "disable", "remove"} and args.plugin_id is None
    ):
        project = load_project(args.path)
    plugin_id = args.plugin_id or (project.plugin_id if project is not None else None)
    with DevServerClient(args.host, args.port, timeout=args.timeout) as client:
        if args.action == "ping":
            response = client.ping()
        elif args.action == "list":
            response = client.plugins()
        elif args.action == "write":
            if project is None or plugin_id is None:
                raise OSError("write needs a project path")
            report = check_project(project.root)
            if not report.ok:
                raise OSError("project check failed; run nover check for details")
            entry = project.entry if args.raw else bundle_project(project.root)
            response = client.write(plugin_id, entry.read_text(encoding="utf-8"))
            if args.reload:
                response = {"write": response, "reload": client.reload(plugin_id)}
        elif plugin_id is None:
            raise OSError(f"{args.action} needs --plugin-id or a project path")
        elif args.action == "reload":
            response = client.reload(plugin_id)
        elif args.action == "enable":
            response = client.enable(plugin_id)
        elif args.action == "disable":
            response = client.disable(plugin_id)
        elif args.action == "remove":
            response = client.remove(plugin_id)
        else:
            raise AssertionError(f"unhandled dev action: {args.action}")
    print(json.dumps(response, ensure_ascii=False, indent=2, default=str))
    return 0


def _find_adb(value: str | None) -> Path | None:
    candidates = (
        value,
        os.environ.get("NOVER_ADB"),
        shutil.which("adb"),
        r"C:\platform-tools\adb.exe",
    )
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return Path(candidate).resolve()
    return None


def _adb_devices(adb: Path) -> list[tuple[str, str, str]]:
    result = subprocess.run(
        [str(adb), "devices", "-l"],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    if result.returncode != 0:
        raise OSError(result.stderr.strip() or "adb devices failed")
    devices: list[tuple[str, str, str]] = []
    for line in result.stdout.splitlines()[1:]:
        parts = line.split(maxsplit=2)
        if len(parts) >= 2:
            devices.append((parts[0], parts[1], parts[2] if len(parts) == 3 else ""))
    return devices


def _guess_id(name: str) -> str:
    value = re.sub(r"[^A-Za-z0-9_-]+", "_", name.strip()).strip("_-").lower()
    if not value or not value[0].isalpha():
        value = f"plugin_{value}" if value else "my_plugin"
    return value[:32]


def _guess_name(plugin_id: str) -> str:
    return " ".join(part.capitalize() for part in re.split(r"[-_]", plugin_id) if part)
