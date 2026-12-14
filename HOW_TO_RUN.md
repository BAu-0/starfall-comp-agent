# How to Run the Starfall Compensation Review Agent

**Principle:** *Python calculates. The AI reviews and explains. People decide.*

This folder (`starfall-agent/`) is self-contained, AI-agnostic, and requires **no API keys** or external credentials. Any AI tool able to read files and run Python code can operate it by following [AGENTS.md](AGENTS.md) and [skills/starfall-review/SKILL.md](skills/starfall-review/SKILL.md).

---

## 1. Prerequisites

- **Python 3.10+** (`python --version`)
- **Packages:** `pip install -r requirements.txt` (`pandas>=2.2`, `openpyxl>=3.1`, `pyyaml>=6`)
- **Optional (recommended):** LibreOffice (`soffice`) for headless Excel formula recalculation and automated `RC-15` Cross-Check. Without LibreOffice, the workbook still contains 100% live formulas that calculate automatically when opened in Excel or Google Sheets (`RC-15` is reported as `NOT RUN`).
- **Optional (for Google Drive storage mode):** Google Drive for desktop.

Verify your setup in one command from the repository root:

```bash
python skills/starfall-review/scripts/run_model.py --check
```

---

## 2. Running in Your AI Tool

| AI Tool | How to open `starfall-agent/` | What to say | Tested (Step 7) |
|---|---|---|---|
| **Antigravity / Gemini CLI / Codex / Claude Code** | Open the `starfall-agent/` folder as your workspace | `"Run the Starfall review."` | *Pending Braulio M1/M3* |
| **Claude (Chat) / ChatGPT (Code Interpreter)** | Upload `starfall-agent-v1.0.zip` into a new chat | `"Unzip starfall-agent-v1.0.zip, read AGENTS.md, and run the Starfall review."` | *Pending Braulio M2/M3* |
| **No AI (Deterministic Backend Only)** | Open a terminal in `starfall-agent/` | `python skills/starfall-review/scripts/run_model.py` | ✅ Verified (`pytest` + CI) |

> **Chat tools note (Claude / ChatGPT):** Chat sandboxes work on an uploaded copy of the folder (Option 1 — Local mode only). Download the generated `Starfall_Comp_Model.xlsx`, `Agent_Review_Report.md`, `payroll_draft.csv`, and `run_log.json` directly from the chat.

---

## 3. Storage Modes (Local Folder vs. Google Drive Folder)

### Option 1 — Local Folder (Default)
No setup required. `config/paths.yaml` points to:
- `data_folder: ./input` (read-only; holds the six source files)
- `results_folder: ./output` (one timestamped folder per run; `output/sample_run/` is the baseline)
- `memory_folder: ./memory` (`decisions.csv` and `run_history.csv`)

### Option 2 — Synced Google Drive Folder
Keep the code repository local (never place `.git` inside Drive). Only move data, results, and memory to Drive:
1. Install **Google Drive for desktop** and sign in.
2. In Drive, create `Starfall Data/` containing `input/`, `output/`, and `memory/`.
3. Copy the six source files into `Starfall Data/input/`.
4. Edit `config/paths.yaml` once to point `data_folder`, `results_folder`, and `memory_folder` to those synced paths.
5. Run `"Run the Starfall review."` Results sync directly into Drive with Drive's version history.

---

## 4. Replacing a Source File (Same-Schema Update)

Filenames inside `data_folder` do not matter — sources are identified strictly by exact sheet names and column headers.
1. Remove the old file for that source from `data_folder` (keep a copy outside `data_folder` so there are never two candidates for the same source).
2. Drop the replacement file into `data_folder`.
3. Tell your AI tool: `"Run the Starfall review."`
4. Do **not** edit code, config, formulas, or `AGENTS.md`. Check `change_report.md` and `Agent_Review_Report.md` for what changed and what did not change.

---

## 5. What a Run Looks Like (Example Chat Output)

```text
Starfall review complete — Run 2026-12-14_163000
Checks: ALL CHECKS PASS · Code: VERIFIED · Notes: 19 accepted, 0 pending human review
Totals: forecast incentive cost USD 374,768.74 (60.4% of the global envelope).
Payroll draft: 41 Ready, 19 Hold, 0 Rejected. Nothing has been released.
Items that block payroll (P1):
- Duplicate Employee ID STF007 (rows 8, 19) — USD 36,406.73 on Hold — HRIS
  Source: 01_Starfall_Workday_Roster.csv rows [8, 19] | Workbook: Exceptions > EX-005, EX-006
  Question: Which roster row is the true STF007, and what ID should be assigned to the other record?
- Missing Compensation Level STF014 (row 15) — Blocked — HRIS
  Source: 01_Starfall_Workday_Roster.csv row [15] | Workbook: Exceptions > EX-003
  Question: What is STF014's official Compensation Level?
...
Your files: output/2026-12-14_163000/ -> Agent_Review_Report.md · Starfall_Comp_Model.xlsx · payroll_draft.csv · run_log.json
What do you decide on the P1 items? Please include your name.
```

---

## 6. Recording a Human Decision

When a human owner decides an item, state the decision **with your name**, for example:
> *"My name is Braulio Gonzalez. For STF014, set Compensation Level to P3."*

The AI records it in `memory/decisions.csv` via `record_decision.py` (never editing source files) and reruns the model so the new report shows the exact **Decision impact**.

---

## 7. Release & Full Documentation

- **Baseline sample output:** `output/sample_run/`
- **Runbook & Maintenance Handover:** [docs/Runbook_and_Handover.md](docs/Runbook_and_Handover.md)
- **Safeguards & Operating Boundaries:** [docs/Safeguards_and_Boundaries.md](docs/Safeguards_and_Boundaries.md)
- **Design Decisions:** [docs/Design_Decisions.md](docs/Design_Decisions.md)
- **Test Evidence:** [docs/Test_Evidence.md](docs/Test_Evidence.md)
- **AI-Use Log:** `docs/AI_Use_Log.xlsx`
