"""Record a human decision in memory/decisions.csv with mandatory approver name and exact quote."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path = [p for p in sys.path if Path(p).resolve() != SCRIPT_DIR]
sys.path.append(str(SCRIPT_DIR))

from starfall.decisions import record_decision
from starfall.io import discover_sources, load_sources
from starfall.paths import get_repo_root, load_paths
from starfall.rules import parse_rules
from starfall.runlog import find_latest_run_folder


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Record a human decision in memory/decisions.csv.")
    parser.add_argument("--key", required=True, help="Stable exception key from the latest run.")
    parser.add_argument(
        "--type",
        required=True,
        dest="decision_type",
        help="Decision type: CORRECT_VALUE, EXCLUDE_FROM_PAYROLL, KEEP_ON_HOLD, ESCALATE.",
    )
    parser.add_argument("--field", default=None, help="Field name (required for CORRECT_VALUE).")
    parser.add_argument("--value", default=None, help="New value (required for CORRECT_VALUE).")
    parser.add_argument("--row", type=int, default=None, help="Optional explicit source row number.")
    parser.add_argument("--by", default="", help="Human decision-maker name (required).")
    parser.add_argument("--quote", default="", help="Exact words spoken/written by the decision-maker (required).")
    parser.add_argument("--tool", default="cli", help="Name of AI tool or operator recording the decision.")
    parser.add_argument("--run", default=None, help="Specific run ID to look up the exception key.")
    parser.add_argument("--paths", default=None, help="Optional paths.yaml override.")
    args = parser.parse_args(argv)

    repo_root = get_repo_root()
    paths = load_paths(args.paths, repo_root=repo_root)

    if args.run:
        run_folder = paths.results_folder / args.run
    else:
        found = find_latest_run_folder(paths.results_folder, paths.memory_folder)
        if found is None:
            print(json.dumps({"ok": False, "message": "No completed run found. Run run_model.py first."}))
            return 1
        run_folder = found

    state_path = run_folder / "engine_state.json"
    if not state_path.is_file():
        print(json.dumps({"ok": False, "message": f"engine_state.json missing in {run_folder}"}))
        return 1

    engine_state = json.loads(state_path.read_text(encoding="utf-8"))
    loaded = load_sources(discover_sources(paths.data_folder))
    rules = parse_rules(loaded)

    ok, row, msg = record_decision(
        memory_folder=paths.memory_folder,
        latest_exceptions=engine_state["exceptions"],
        loaded=loaded,
        rules=rules,
        exception_key=args.key,
        decision_type=args.decision_type,
        decided_by=args.by,
        quote=args.quote,
        field=args.field,
        new_value=args.value,
        row_override=args.row,
        recorded_by_tool=args.tool,
    )
    print(json.dumps({"ok": ok, "message": msg, "decision": row}))
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
