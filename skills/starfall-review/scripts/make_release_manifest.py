"""Generate release_manifest.json with SHA-256 hashes of all code, config, and instruction files."""

from __future__ import annotations

import json
from pathlib import Path
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path = [p for p in sys.path if Path(p).resolve() != SCRIPT_DIR]
sys.path.append(str(SCRIPT_DIR))

from starfall.integrity import write_release_manifest
from starfall.paths import get_repo_root
from starfall.policies import load_controls, load_policies


def main() -> int:
    repo_root = get_repo_root()
    policies = load_policies(repo_root / "config" / "policies.yaml")
    controls = load_controls(repo_root / "config" / "controls.yaml")
    out_path = write_release_manifest(
        repo_root,
        policy_version=policies.policy_version,
        controls_version=controls["controls_version"],
    )
    data = json.loads(out_path.read_text(encoding="utf-8"))
    print(f"Wrote {out_path} ({len(data['files'])} tracked files).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
