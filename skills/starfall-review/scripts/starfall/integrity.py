"""Code, config, and agent-instruction SHA-256 integrity verification."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import subprocess
from typing import Any

from . import MODEL_VERSION

MANIFEST_FILENAME = "release_manifest.json"


def _sha256_normalized_text(path: Path) -> str:
    """Hash tracked text files with LF-normalized line endings so Windows/macOS/Linux match."""
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(raw).hexdigest()


def read_agent_version(repo_root: Path) -> str:
    agents_md = repo_root / "AGENTS.md"
    if not agents_md.is_file():
        return "0.0.0"
    first_lines = agents_md.read_text(encoding="utf-8").splitlines()[:5]
    for line in first_lines:
        m = re.match(r"^\s*agent_version\s*:\s*([0-9]+\.[0-9]+\.[0-9]+)\s*$", line)
        if m:
            return m.group(1)
    return "0.0.0"


def collect_tracked_files(repo_root: Path) -> list[Path]:
    """Return sorted list of files hashed in release_manifest.json."""
    tracked: list[Path] = []
    scripts_dir = repo_root / "skills" / "starfall-review" / "scripts"
    if scripts_dir.is_dir():
        for p in scripts_dir.rglob("*.py"):
            if "__pycache__" not in p.parts:
                tracked.append(p)
    config_dir = repo_root / "config"
    if config_dir.is_dir():
        for p in config_dir.glob("*.yaml"):
            tracked.append(p)
    for rel in ("AGENTS.md", "skills/starfall-review/SKILL.md"):
        p = repo_root / rel
        if p.is_file():
            tracked.append(p)
    return sorted(set(tracked), key=lambda p: p.relative_to(repo_root).as_posix())


def compute_current_hashes(repo_root: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for p in collect_tracked_files(repo_root):
        rel = p.relative_to(repo_root).as_posix()
        result[rel] = _sha256_normalized_text(p)
    return result


def get_git_status(repo_root: Path) -> dict[str, Any]:
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=False,
        )
        dirty = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=False,
        )
        if commit.returncode == 0:
            return {
                "git_commit": commit.stdout.strip(),
                "git_clean": dirty.stdout.strip() == "",
            }
    except OSError:
        pass
    return {"git_commit": None, "git_clean": None}


def check_integrity(repo_root: Path) -> dict[str, Any]:
    """Compare current hashes against release_manifest.json."""
    git_info = get_git_status(repo_root)
    manifest_path = repo_root / MANIFEST_FILENAME
    if not manifest_path.is_file():
        return {
            "status": "NO_MANIFEST",
            "changed_files": [],
            "git_commit": git_info["git_commit"],
            "git_clean": git_info["git_clean"],
        }

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        expected_files: dict[str, str] = manifest.get("files", {})
    except Exception as exc:
        return {
            "status": "MODIFIED",
            "changed_files": [f"{MANIFEST_FILENAME} (unreadable: {exc})"],
            "git_commit": git_info["git_commit"],
            "git_clean": git_info["git_clean"],
        }

    current_files = compute_current_hashes(repo_root)
    changed: list[str] = []
    for rel in sorted(set(expected_files.keys()) | set(current_files.keys())):
        if rel not in expected_files:
            changed.append(f"{rel} (added)")
        elif rel not in current_files:
            changed.append(f"{rel} (deleted)")
        elif current_files[rel] != expected_files[rel]:
            changed.append(rel)

    return {
        "status": "VERIFIED" if not changed else "MODIFIED",
        "changed_files": changed,
        "git_commit": git_info["git_commit"],
        "git_clean": git_info["git_clean"],
    }


def write_release_manifest(
    repo_root: Path,
    *,
    policy_version: str,
    controls_version: str,
) -> Path:
    """Create release_manifest.json with current SHA-256 hashes and version metadata."""
    manifest = {
        "model_version": MODEL_VERSION,
        "agent_version": read_agent_version(repo_root),
        "policy_version": policy_version,
        "controls_version": controls_version,
        "files": compute_current_hashes(repo_root),
    }
    out_path = repo_root / MANIFEST_FILENAME
    out_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return out_path
