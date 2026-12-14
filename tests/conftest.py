"""Shared pytest fixtures for the Starfall test suite."""

from __future__ import annotations

from pathlib import Path
import shutil
import sys
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "skills" / "starfall-review" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

ORIGINALS_DIR = REPO_ROOT / "tests" / "fixtures" / "original"


@pytest.fixture
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture
def originals_dir() -> Path:
    return ORIGINALS_DIR


@pytest.fixture
def temp_workspace(tmp_path: Path):
    """Create an isolated data/results/memory workspace populated with pristine originals."""
    data_dir = tmp_path / "input"
    results_dir = tmp_path / "output"
    memory_dir = tmp_path / "memory"
    data_dir.mkdir()
    results_dir.mkdir()
    memory_dir.mkdir()
    for src in ORIGINALS_DIR.iterdir():
        if src.is_file():
            shutil.copy2(src, data_dir / src.name)
    paths_yaml = tmp_path / "paths.yaml"
    paths_yaml.write_text(
        f"data_folder: \"{data_dir.as_posix()}\"\n"
        f"results_folder: \"{results_dir.as_posix()}\"\n"
        f"memory_folder: \"{memory_dir.as_posix()}\"\n",
        encoding="utf-8",
    )
    return {
        "root": tmp_path,
        "data": data_dir,
        "results": results_dir,
        "memory": memory_dir,
        "paths_yaml": paths_yaml,
    }
