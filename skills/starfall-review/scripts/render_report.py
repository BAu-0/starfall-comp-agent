"""Render Agent_Review_Report.md strictly from validated notes and engine numbers."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path = [p for p in sys.path if Path(p).resolve() != SCRIPT_DIR]
sys.path.append(str(SCRIPT_DIR))

from starfall.integrity import read_agent_version
from starfall.paths import get_repo_root, load_paths
from starfall.report import render_review_report
from starfall.runlog import find_latest_run_folder
from starfall.workbook import update_workbook_recommendations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build Agent_Review_Report.md from validated notes.")
    parser.add_argument("--run", default=None, help="Run ID to render (defaults to latest completed run).")
    parser.add_argument("--paths", default=None, help="Optional paths.yaml override.")
    args = parser.parse_args(argv)

    repo_root = get_repo_root()
    paths = load_paths(args.paths, repo_root=repo_root)
    if args.run:
        run_folder = paths.results_folder / args.run
    else:
        found = find_latest_run_folder(paths.results_folder, paths.memory_folder)
        if found is None:
            print("ERROR: no completed run folder found.")
            return 1
        run_folder = found

    state_path = run_folder / "engine_state.json"
    val_path = run_folder / "notes_validated.json"
    if not state_path.is_file():
        print(f"ERROR: engine_state.json missing in {run_folder}")
        return 1
    if not val_path.is_file():
        print(f"ERROR: notes_validated.json missing in {run_folder}. Run check_notes.py first.")
        return 1

    engine_state = json.loads(state_path.read_text(encoding="utf-8"))
    validated = json.loads(val_path.read_text(encoding="utf-8"))
    agent_version = read_agent_version(repo_root)

    md = render_review_report(
        engine_state=engine_state,
        validated=validated,
        changes=engine_state.get("changes", {}),
        agent_version=agent_version,
    )
    out_path = run_folder / "Agent_Review_Report.md"
    out_path.write_text(md, encoding="utf-8")

    wb_update = update_workbook_recommendations(
        workbook_path=run_folder / "Starfall_Comp_Model.xlsx",
        validated=validated,
        engine_state=engine_state,
    )
    print(
        json.dumps(
            {
                "run_id": engine_state["run_id"],
                "report": str(out_path),
                "workbook_recommendations_updated": wb_update.get("updated", False),
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
