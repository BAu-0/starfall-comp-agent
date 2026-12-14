"""Read-only inspection CLI for the agent (never writes files, never outputs employee names)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path = [p for p in sys.path if Path(p).resolve() != SCRIPT_DIR]
sys.path.append(str(SCRIPT_DIR))

from starfall.paths import get_repo_root, load_paths
from starfall.runlog import find_latest_run_folder


def _load_state(args: argparse.Namespace) -> dict:
    paths = load_paths(args.paths, repo_root=get_repo_root())
    if args.run:
        run_folder = paths.results_folder / args.run
    else:
        found = find_latest_run_folder(paths.results_folder, paths.memory_folder)
        if found is None:
            raise FileNotFoundError("No completed run found in results_folder.")
        run_folder = found
    state_path = run_folder / "engine_state.json"
    if not state_path.is_file():
        raise FileNotFoundError(f"engine_state.json not found in {run_folder}")
    return json.loads(state_path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only inspection tool for Starfall runs.")
    parser.add_argument("command", choices=["employee", "lines", "equity", "range", "rule", "exception", "changes"])
    parser.add_argument("argument", nargs="?", default="")
    parser.add_argument("--run", default=None, help="Specific run ID (defaults to latest completed run).")
    parser.add_argument("--paths", default=None, help="Optional paths.yaml override.")
    args = parser.parse_args(argv)

    try:
        state = _load_state(args)
    except Exception as exc:
        print(json.dumps({"error": str(exc)}))
        return 1

    cmd = args.command
    arg = (args.argument or "").strip()

    if cmd == "employee":
        matches = [
            e for e in state["employees"]
            if e.get("employee_id") == arg or e.get("row_key") == arg
        ]
        result = {"run_id": state["run_id"], "query": arg, "matches": matches}
    elif cmd == "lines":
        matches = [
            l for l in state["payroll_lines"]
            if l.get("employee_id") == arg or l.get("row_key") == arg
        ]
        result = {"run_id": state["run_id"], "query": arg, "lines": matches}
    elif cmd == "equity":
        matches = [
            eq for eq in state["equity_rows"]
            if eq.get("employee_id") == arg or eq.get("grant_id") == arg
        ]
        result = {"run_id": state["run_id"], "query": arg, "equity_rows": matches}
    elif cmd == "range":
        matches = [
            r for r in state["salary_ranges"]
            if r.get("range_key") == arg or arg.lower() in r.get("range_key", "").lower()
        ]
        result = {"run_id": state["run_id"], "query": arg, "ranges": matches}
    elif cmd == "rule":
        matches = [
            r for r in state["rules"]
            if arg.lower() in r.get("name", "").lower() or arg.lower() in r.get("source_ref", "").lower()
        ]
        result = {"run_id": state["run_id"], "query": arg, "rules": matches}
    elif cmd == "exception":
        matches = [
            e for e in state["exceptions"]
            if e.get("exception_id") == arg or e.get("key") == arg
        ]
        result = {"run_id": state["run_id"], "query": arg, "exceptions": matches}
    else:  # changes
        result = {"run_id": state["run_id"], "changes": state.get("changes", {})}

    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
