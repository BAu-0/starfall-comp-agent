"""Mechanical validator CLI (check_notes.py) enforcing V1-V11 once per run."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path = [p for p in sys.path if Path(p).resolve() != SCRIPT_DIR]
sys.path.append(str(SCRIPT_DIR))

from starfall.paths import get_repo_root, load_paths
from starfall.policies import load_controls
from starfall.runlog import find_latest_run_folder, update_run_history_notes, write_json
from starfall.validate import validate_notes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate agent notes.json against rules V1-V11.")
    parser.add_argument("--run", default=None, help="Run ID to validate (defaults to latest completed run).")
    parser.add_argument("--paths", default=None, help="Optional paths.yaml override.")
    parser.add_argument("--controls", default=None, help="Optional controls.yaml override.")
    args = parser.parse_args(argv)

    repo_root = get_repo_root()
    paths = load_paths(args.paths, repo_root=repo_root)
    controls_path = Path(args.controls) if args.controls else paths.config_folder / "controls.yaml"
    controls = load_controls(controls_path)

    if args.run:
        run_folder = paths.results_folder / args.run
    else:
        found = find_latest_run_folder(paths.results_folder, paths.memory_folder)
        if found is None:
            print("ERROR: no completed run folder found.")
            return 1
        run_folder = found

    state_path = run_folder / "engine_state.json"
    brief_path = run_folder / "agent_brief.json"
    if not state_path.is_file() or not brief_path.is_file():
        print(f"ERROR: engine_state.json or agent_brief.json missing in {run_folder}")
        return 1

    engine_state = json.loads(state_path.read_text(encoding="utf-8"))
    brief = json.loads(brief_path.read_text(encoding="utf-8"))

    validated = validate_notes(
        run_folder=run_folder,
        engine_state=engine_state,
        brief=brief,
        controls=controls,
        data_folder=paths.data_folder,
    )
    write_json(run_folder / "notes_validated.json", validated)

    # Update run_log.json & run_history.csv with validation summary
    vsum = validated["summary"]
    run_log_path = run_folder / "run_log.json"
    if run_log_path.is_file():
        rlog = json.loads(run_log_path.read_text(encoding="utf-8"))
        rlog["agent"] = {
            "author_tool": validated.get("author_tool"),
            **vsum,
        }
        write_json(run_log_path, rlog)
    update_run_history_notes(paths.memory_folder, engine_state["run_id"], vsum["accepted"], vsum["pending"])

    print(
        json.dumps(
            {
                "run_id": engine_state["run_id"],
                "accepted": vsum["accepted"],
                "rejected": vsum["rejected"],
                "pending": vsum["pending"],
                "proposed_changes": len(validated["proposed_changes"]),
                "ceo_summary_status": validated["ceo_summary"]["status"],
                "change_summary_status": validated["change_summary"]["status"],
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
