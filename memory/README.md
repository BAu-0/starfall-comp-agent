# Memory Folder

This folder stores persistent runtime state across compensation review runs. These CSV files are created on first use and are git-ignored.

- `decisions.csv` — Human decisions recorded via `record_decision.py` (with approver name, exact quote, timestamp, and validation status). Applied as an in-memory corrections layer; original source files in `input/` are never modified.
- `run_history.csv` — One append-only summary row per completed or stopped run, used to compute run-over-run change reports.
- `session_operator.json` — Illustrative demo control storing the authorized reviewer name for the active conversation; reset automatically when a new conversation starts.
