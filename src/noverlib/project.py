"""Plugin project validation, vendoring and deterministic archive creation."""

from __future__ import annotations

import ast
import base64
import hashlib
import json
import os
import re
import shutil
import tempfile
import tomllib
import zipfile
import zlib
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from noverlib._version import __version__
from noverlib.errors import ConfigError

PLUGIN_ID_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{1,31}\Z")
METADATA_TYPES: dict[str, type[Any] | tuple[type[Any], ...]] = {
    "__id__": str,
    "__name__": str,
    "__description__": str,
    "__author__": str,
    "__version__": str,
    "__icon__": str,
    "__app_version__": str,
    "__sdk_version__": str,
    "__requirements__": list,
}


@dataclass(frozen=True, slots=True)
class ProjectConfig:
    root: Path
    config_file: Path
    entry: Path
    plugin_id: str
    name: str
    version: str
    vendor_dir: Path
    dist_dir: Path


@dataclass(frozen=True, slots=True)
class CheckIssue:
    level: str
    code: str
    message: str
    line: int | None = None


@dataclass(frozen=True, slots=True)
class CheckReport:
    project: ProjectConfig
    metadata: Mapping[str, Any]
    issues: tuple[CheckIssue, ...]

    @property
    def ok(self) -> bool:
        return not any(issue.level == "error" for issue in self.issues)

    @property
    def errors(self) -> tuple[CheckIssue, ...]:
        return tuple(issue for issue in self.issues if issue.level == "error")

    @property
    def warnings(self) -> tuple[CheckIssue, ...]:
        return tuple(issue for issue in self.issues if issue.level == "warning")


def load_project(path: str | Path = ".") -> ProjectConfig:
    """Load and boundary-check nover.toml from a directory or explicit path."""

    requested = Path(path).expanduser().resolve()
    config_file = requested if requested.is_file() else requested / "nover.toml"
    if not config_file.is_file():
        raise ConfigError(f"project config not found: {config_file}")
    try:
        data = tomllib.loads(config_file.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ConfigError(f"could not read {config_file}: {error}") from error
    plugin = data.get("plugin")
    build = data.get("build", {})
    if not isinstance(plugin, dict) or not isinstance(build, dict):
        raise ConfigError("nover.toml needs [plugin] and optional [build] tables")
    plugin_id = _required_text(plugin, "id")
    if not PLUGIN_ID_RE.fullmatch(plugin_id):
        raise ConfigError(
            "plugin.id must be 2-32 chars, start with a letter and contain only "
            "latin letters, digits, _ or -"
        )
    # путь наружу не выпускаю а то cleanup щас другой проект сожрет
    # один раз такое увидиш и тип делаешь сальто без возврата
    root = config_file.parent.resolve()
    entry = _inside(root, root / _required_text(plugin, "entry"), "plugin.entry")
    vendor_dir = _inside(root, root / str(build.get("vendor_dir", "_vendor")), "build.vendor_dir")
    dist_dir = _inside(root, root / str(build.get("dist_dir", "dist")), "build.dist_dir")
    return ProjectConfig(
        root=root,
        config_file=config_file,
        entry=entry,
        plugin_id=plugin_id,
        name=_required_text(plugin, "name"),
        version=str(plugin.get("version", "1.0.0")),
        vendor_dir=vendor_dir,
        dist_dir=dist_dir,
    )


def check_project(path: str | Path = ".") -> CheckReport:
    """Validate static metadata and the public plugin class without importing it."""

    project = load_project(path)
    issues: list[CheckIssue] = []
    if not project.entry.is_file():
        issues.append(
            CheckIssue("error", "ENTRY_MISSING", f"entry file not found: {project.entry}")
        )
        return CheckReport(project, {}, tuple(issues))
    try:
        source = project.entry.read_text(encoding="utf-8")
    except OSError as error:
        issues.append(CheckIssue("error", "ENTRY_READ", f"could not read entry: {error}"))
        return CheckReport(project, {}, tuple(issues))
    # плагин не запускаю ток ast
    # check должен чекать а не майнить пока никто не смотрит
    # метадату хост кста так же читает
    try:
        tree = ast.parse(source, filename=str(project.entry))
    except SyntaxError as error:
        issues.append(CheckIssue("error", "SYNTAX", error.msg, error.lineno))
        return CheckReport(project, {}, tuple(issues))

    metadata, metadata_issues = _read_metadata(tree)
    issues.extend(metadata_issues)
    for required in ("__id__", "__name__"):
        if required not in metadata:
            issues.append(CheckIssue("error", "METADATA_MISSING", f"missing {required}"))
    if metadata.get("__id__") != project.plugin_id:
        issues.append(
            CheckIssue(
                "error",
                "ID_MISMATCH",
                f"nover.toml id {project.plugin_id!r} differs from "
                f"__id__ {metadata.get('__id__')!r}",
            )
        )
    if metadata.get("__name__") != project.name:
        issues.append(
            CheckIssue(
                "warning",
                "NAME_MISMATCH",
                f"nover.toml name {project.name!r} differs from "
                f"__name__ {metadata.get('__name__')!r}",
            )
        )
    if metadata.get("__version__", "1.0.0") != project.version:
        issues.append(
            CheckIssue(
                "warning",
                "VERSION_MISMATCH",
                f"nover.toml version {project.version!r} differs from "
                f"__version__ {metadata.get('__version__')!r}",
            )
        )
    plugin_classes = [node for node in tree.body if _is_nover_plugin_class(node)]
    if not plugin_classes:
        issues.append(
            CheckIssue("error", "PLUGIN_CLASS", "entry needs a class inheriting from NoverPlugin")
        )
    elif len(plugin_classes) > 1:
        issues.append(
            CheckIssue(
                "warning",
                "PLUGIN_CLASS_MANY",
                "entry contains multiple NoverPlugin classes",
            )
        )
    requirements = metadata.get("__requirements__", [])
    if isinstance(requirements, list) and not all(isinstance(item, str) for item in requirements):
        issues.append(
            CheckIssue("error", "REQUIREMENTS_TYPE", "__requirements__ must contain only strings")
        )
    if "__app_version__" not in metadata:
        issues.append(
            CheckIssue("warning", "APP_VERSION", "__app_version__ is not declared")
        )
    if "__sdk_version__" not in metadata:
        issues.append(
            CheckIssue("warning", "SDK_VERSION", "__sdk_version__ is not declared")
        )
    return CheckReport(project, metadata, tuple(issues))


def vendor_project(path: str | Path = ".") -> Path:
    """Install the current NoverLib package into the project's isolated vendor directory."""

    project = load_project(path)
    source = Path(__file__).resolve().parent
    target = project.vendor_dir / "noverlib"
    project.vendor_dir.mkdir(parents=True, exist_ok=True)
    # собираю в staging потом меняю целиком
    # поверх старого копировать нельзя там мертвые файлы остаются
    staging = Path(tempfile.mkdtemp(prefix=".noverlib-", dir=project.vendor_dir)) / "noverlib"
    backup = project.vendor_dir / ".noverlib-old"
    try:
        shutil.copytree(
            source,
            staging,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
        )
        if backup.exists():
            shutil.rmtree(backup)
        if target.exists():
            os.replace(target, backup)
        os.replace(staging, target)
        if backup.exists():
            shutil.rmtree(backup)
    except OSError as error:
        if not target.exists() and backup.exists():
            os.replace(backup, target)
        raise ConfigError(f"could not vendor NoverLib: {error}") from error
    finally:
        staging_root = staging.parent
        if staging_root.exists():
            shutil.rmtree(staging_root)
    return target


def pack_project(path: str | Path = ".", *, vendor: bool = True) -> Path:
    """Create a deterministic zip for deployment or manual extraction."""

    report = check_project(path)
    if not report.ok:
        messages = "; ".join(issue.message for issue in report.errors)
        raise ConfigError(f"project check failed: {messages}")
    project = report.project
    if vendor:
        vendor_project(project.config_file)
    project.dist_dir.mkdir(parents=True, exist_ok=True)
    archive = project.dist_dir / f"{project.plugin_id}-{project.version}.zip"
    entries: list[tuple[Path, str]] = [(project.entry, project.entry.name)]
    if vendor and project.vendor_dir.is_dir():
        entries.extend(
            (file, file.relative_to(project.root).as_posix())
            for file in _files(project.vendor_dir)
        )
    try:
        with zipfile.ZipFile(
            archive,
            "w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=9,
        ) as zip_file:
            for source, archive_name in sorted(entries, key=lambda item: item[1]):
                # время в архиве фиксированное
                # иначе два одинаковых билда внезапно разные
                # АХАХАХА релизная инженерия
                info = zipfile.ZipInfo(archive_name, date_time=(2020, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                zip_file.writestr(info, source.read_bytes())
    except OSError as error:
        raise ConfigError(f"could not create archive {archive}: {error}") from error
    return archive


def bundle_project(path: str | Path = ".") -> Path:
    """Embed the runtime into one host-compatible Python plugin file."""

    report = check_project(path)
    if not report.ok:
        messages = "; ".join(issue.message for issue in report.errors)
        raise ConfigError(f"project check failed: {messages}")
    project = report.project
    source = project.entry.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(project.entry))
    insert_line = _noverlib_import_line(tree)
    if insert_line is None:
        raise ConfigError("entry must import noverlib directly for single-file bundling")
    runtime = _runtime_sources()
    # бутстрап перед первым noverlib
    # future не трогаем он обидчивый
    # метадату тоже а то хост ее глазами ast ищет
    # чисто разминирую питон
    bootstrap = _bundle_bootstrap(runtime)
    lines = source.splitlines(keepends=True)
    lines.insert(insert_line - 1, f"{bootstrap}\n")
    bundled = "".join(lines)
    try:
        compile(bundled, str(project.entry), "exec")
    except SyntaxError as error:
        raise ConfigError(f"generated single-file plugin is invalid: {error}") from error
    project.dist_dir.mkdir(parents=True, exist_ok=True)
    output = project.dist_dir / project.entry.name
    try:
        output.write_text(bundled, encoding="utf-8", newline="\n")
    except OSError as error:
        raise ConfigError(f"could not write bundled plugin {output}: {error}") from error
    return output


def create_project(
    path: str | Path,
    *,
    plugin_id: str,
    name: str,
    author: str = "Your Name",
) -> ProjectConfig:
    """Create the bundled beginner project without overwriting existing files."""

    if not PLUGIN_ID_RE.fullmatch(plugin_id):
        raise ConfigError(
            "plugin id must be 2-32 chars, start with a letter and contain only "
            "latin letters, digits, _ or -"
        )
    root = Path(path).expanduser().resolve()
    if root.exists() and any(root.iterdir()):
        raise ConfigError(f"target directory is not empty: {root}")
    root.mkdir(parents=True, exist_ok=True)
    replacements = {
        "PLUGIN_ID": plugin_id,
        "PLUGIN_CLASS": "".join(
            part[:1].upper() + part[1:] for part in re.split(r"[-_]", plugin_id) if part
        )
        + "Plugin",
        "PLUGIN_NAME": name,
        "PLUGIN_AUTHOR": author,
        "NOVERLIB_VERSION": __version__,
    }
    template_root = Path(__file__).resolve().parent / "templates" / "plugin"
    outputs = {
        "nover.toml.txt": root / "nover.toml",
        "plugin.py.txt": root / f"{plugin_id}.py",
        "test_plugin.py.txt": root / "tests" / "test_plugin.py",
        "README.md.txt": root / "README.md",
        "gitignore.txt": root / ".gitignore",
    }
    for template_name, output in outputs.items():
        try:
            content = (template_root / template_name).read_text(encoding="utf-8")
        except OSError as error:
            raise ConfigError(f"bundled template is missing: {template_name}") from error
        for key, value in replacements.items():
            content = content.replace(f"{{{{{key}}}}}", value)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(content, encoding="utf-8", newline="\n")
    return load_project(root)


def _read_metadata(tree: ast.Module) -> tuple[dict[str, Any], list[CheckIssue]]:
    metadata: dict[str, Any] = {}
    issues: list[CheckIssue] = []
    for node in tree.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        value_node = node.value
        for target in targets:
            if not isinstance(target, ast.Name) or target.id not in METADATA_TYPES:
                continue
            if value_node is None:
                issues.append(
                    CheckIssue(
                        "error",
                        "METADATA_DYNAMIC",
                        f"{target.id} must have a plain literal value",
                        node.lineno,
                    )
                )
                continue
            try:
                # в метадате ток литералы
                # вызов функции туда сунул ну поздравляю хост ее не запускает
                value = ast.literal_eval(value_node)
            except (ValueError, TypeError):
                issues.append(
                    CheckIssue(
                        "error",
                        "METADATA_DYNAMIC",
                        f"{target.id} must be a plain literal because the host parses it with AST",
                        node.lineno,
                    )
                )
                continue
            expected = METADATA_TYPES[target.id]
            if not isinstance(value, expected):
                issues.append(
                    CheckIssue(
                        "error",
                        "METADATA_TYPE",
                        f"{target.id} has invalid type {type(value).__name__}",
                        node.lineno,
                    )
                )
                continue
            metadata[target.id] = value
    return metadata, issues


def _is_nover_plugin_class(node: ast.stmt) -> bool:
    if not isinstance(node, ast.ClassDef):
        return False
    for base in node.bases:
        if isinstance(base, ast.Name) and base.id == "NoverPlugin":
            return True
        if isinstance(base, ast.Attribute) and base.attr == "NoverPlugin":
            return True
    return False


def _required_text(table: Mapping[str, Any], key: str) -> str:
    value = table.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"plugin.{key} must be a non-empty string")
    return value.strip()


def _inside(root: Path, path: Path, label: str) -> Path:
    resolved = path.resolve()
    try:
        resolved.relative_to(root)
    except ValueError as error:
        raise ConfigError(f"{label} must stay inside the project directory") from error
    return resolved


def _files(root: Path) -> Iterator[Path]:
    for file in root.rglob("*"):
        if file.is_file() and "__pycache__" not in file.parts and file.suffix != ".pyc":
            yield file


def _noverlib_import_line(tree: ast.Module) -> int | None:
    for node in tree.body:
        if (
            isinstance(node, ast.ImportFrom)
            and node.module
            and (node.module == "noverlib" or node.module.startswith("noverlib."))
        ):
            return node.lineno
        if isinstance(node, ast.Import) and any(
            alias.name == "noverlib" or alias.name.startswith("noverlib.")
            for alias in node.names
        ):
            return node.lineno
    return None


def _runtime_sources() -> dict[str, str]:
    root = Path(__file__).resolve().parent
    # cli и builder в телефон не едут
    # библиотека которая внутри себя пакует библиотеку это уже итальянский брейнрот
    # тралалеро архиверо
    excluded = {"cli.py", "project.py"}
    sources: dict[str, str] = {}
    for file in sorted(root.glob("*.py")):
        if file.name in excluded:
            continue
        sources[f"noverlib/{file.name}"] = file.read_text(encoding="utf-8")
    return sources


def _bundle_bootstrap(sources: Mapping[str, str]) -> str:
    # zipimport хочет файл а у меня bytes
    # временный файл на андроиде это права уборка гонки и остальная ярмарка
    # поэтому свой мелкий importer
    # я тоже не рад
    packed = zlib.compress(
        json.dumps(sources, ensure_ascii=False, sort_keys=True).encode("utf-8"),
        level=9,
    )
    encoded = base64.b85encode(packed).decode("ascii")
    chunks = "\n    ".join(
        repr(encoded[index : index + 100]) for index in range(0, len(encoded), 100)
    )
    digest = hashlib.sha256(packed).hexdigest()
    return f'''# NoverLib {__version__} single-file runtime: {digest}
import base64 as _nover_b64
import importlib.abc as _nover_import_abc
import importlib.util as _nover_import_util
import json as _nover_json
import sys as _nover_sys
import zlib as _nover_zlib

_NOVERLIB_DATA = (
    {chunks}
)
_NOVERLIB_FILES = _nover_json.loads(
    _nover_zlib.decompress(_nover_b64.b85decode(_NOVERLIB_DATA)).decode("utf-8")
)


class _NoverLibFinder(_nover_import_abc.MetaPathFinder, _nover_import_abc.Loader):
    def find_spec(self, fullname, path=None, target=None):
        del path, target
        module_path = fullname.replace(".", "/")
        package_file = module_path + "/__init__.py"
        module_file = module_path + ".py"
        if package_file in _NOVERLIB_FILES:
            return _nover_import_util.spec_from_loader(fullname, self, is_package=True)
        if module_file in _NOVERLIB_FILES:
            return _nover_import_util.spec_from_loader(fullname, self, is_package=False)
        return None

    def create_module(self, spec):
        del spec
        return None

    def exec_module(self, module):
        module_path = module.__name__.replace(".", "/")
        package_file = module_path + "/__init__.py"
        source_file = package_file if package_file in _NOVERLIB_FILES else module_path + ".py"
        module.__file__ = "<nover-bundle>/" + source_file
        if source_file == package_file:
            module.__path__ = []
        exec(compile(_NOVERLIB_FILES[source_file], module.__file__, "exec"), module.__dict__)


if "noverlib" in _nover_sys.modules:
    _nover_loaded_version = getattr(_nover_sys.modules["noverlib"], "__version__", None)
    if _nover_loaded_version != "{__version__}":
        raise ImportError(
            "embedded NoverLib {__version__} conflicts with already loaded "
            + repr(_nover_loaded_version)
        )
else:
    _nover_sys.meta_path.insert(0, _NoverLibFinder())
'''
