"""Configuration path resolution and folder safety checks."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import tempfile
import yaml

from . import StopError

REQUIRED_PATH_KEYS = ("data_folder", "results_folder", "memory_folder")


@dataclass(frozen=True)
class ResolvedPaths:
    repo_root: Path
    paths_file: Path
    config_folder: Path
    data_folder: Path
    results_folder: Path
    memory_folder: Path

    def as_dict(self) -> dict[str, str]:
        return {
            "repo_root": str(self.repo_root),
            "paths_file": str(self.paths_file),
            "data": str(self.data_folder),
            "results": str(self.results_folder),
            "memory": str(self.memory_folder),
        }


def get_repo_root() -> Path:
    """Return repository root relative to this module."""
    return Path(__file__).resolve().parents[4]


def _resolve_folder(raw_value: str, repo_root: Path) -> Path:
    expanded = Path(raw_value).expanduser()
    if not expanded.is_absolute():
        expanded = repo_root / expanded
    return expanded.resolve()


def _verify_writable(folder: Path, key: str) -> None:
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            prefix=".starfall_write_check_",
            suffix=".tmp",
            dir=str(folder),
            delete=False,
            encoding="utf-8",
        ) as handle:
            handle.write("ok")
            tmp_path = Path(handle.name)
    except OSError as exc:
        raise StopError(
            f"STOP: folder is not writable: {folder} (config/paths.yaml › {key}): {exc}",
            code="STOP_FOLDER_NOT_WRITABLE",
            details={"key": key, "path": str(folder)},
        ) from exc
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def load_paths(
    paths_file: Path | str | None = None,
    repo_root: Path | None = None,
) -> ResolvedPaths:
    """Load and validate config/paths.yaml. Never writes to data_folder."""
    root = (repo_root or get_repo_root()).resolve()
    config_folder = (root / "config").resolve()

    if paths_file is None:
        cfg_path = config_folder / "paths.yaml"
    else:
        cfg_path = Path(paths_file).expanduser()
        if not cfg_path.is_absolute():
            cfg_path = (root / cfg_path).resolve()
        else:
            cfg_path = cfg_path.resolve()

    if not cfg_path.is_file():
        raise StopError(
            f"STOP: paths configuration file not found: {cfg_path}",
            code="STOP_PATHS_FILE_MISSING",
            details={"paths_file": str(cfg_path)},
        )

    try:
        raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise StopError(
            f"STOP: unable to parse paths configuration {cfg_path}: {exc}",
            code="STOP_PATHS_PARSE",
        ) from exc

    if not isinstance(raw, dict):
        raise StopError(
            f"STOP: invalid paths configuration in {cfg_path}: expected a YAML mapping.",
            code="STOP_PATHS_INVALID",
        )

    unknown_keys = sorted(set(raw.keys()) - set(REQUIRED_PATH_KEYS))
    if unknown_keys:
        raise StopError(
            f"STOP: unknown key(s) in {cfg_path.name}: {', '.join(unknown_keys)}",
            code="STOP_PATHS_UNKNOWN_KEY",
            details={"unknown_keys": unknown_keys},
        )

    missing_keys = [k for k in REQUIRED_PATH_KEYS if k not in raw or not str(raw[k]).strip()]
    if missing_keys:
        raise StopError(
            f"STOP: missing key(s) in {cfg_path.name}: {', '.join(missing_keys)}",
            code="STOP_PATHS_MISSING_KEY",
            details={"missing_keys": missing_keys},
        )

    resolved: dict[str, Path] = {}
    for key in REQUIRED_PATH_KEYS:
        folder = _resolve_folder(str(raw[key]).strip(), root)
        if not folder.exists() or not folder.is_dir():
            raise StopError(
                f"STOP: folder not found: {folder} (config/paths.yaml › {key})",
                code="STOP_FOLDER_NOT_FOUND",
                details={"key": key, "path": str(folder)},
            )
        resolved[key] = folder

    _verify_writable(resolved["results_folder"], "results_folder")
    _verify_writable(resolved["memory_folder"], "memory_folder")

    return ResolvedPaths(
        repo_root=root,
        paths_file=cfg_path,
        config_folder=config_folder,
        data_folder=resolved["data_folder"],
        results_folder=resolved["results_folder"],
        memory_folder=resolved["memory_folder"],
    )
