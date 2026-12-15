# Starfall Compensation Review Agent — Runbook & Maintenance Handover

**Model Version:** `1.0.0` · **Agent Version:** `1.0.0` · **Policy Version:** `1.0.0` · **Controls Version:** `1.0.0`

---

## 1. Requirements & Installation

1. Install **Python 3.10+**.
2. Clone or unzip `starfall-agent/` to a local folder (outside any cloud-sync folder if using Git).
3. Create a virtual environment and install dependencies:
   ```bash
   python -m venv .venv
   pip install -r requirements.txt
   ```
4. *(Optional, recommended)* Install **LibreOffice** (`soffice`) so `run_model.py` automatically recalculates workbook formulas and executes `RC-15` (Cross-Check).
5. *(Optional, Option 2 storage)* Install **Google Drive for desktop** and configure `config/paths.yaml`.
6. Verify installation:
   ```bash
   python skills/starfall-review/scripts/run_model.py --check
   ```

---

## 2. Normal Operation

### Local Mode (Default)
1. Ensure all six source files are in `input/` (one file per source).
2. Open the folder in any coding-capable AI tool (Antigravity, Claude Code, Gemini CLI, Codex) and ask: *"Run the Starfall review."*
3. Review the chat summary, `output/<RUN_ID>/Agent_Review_Report.md`, `Starfall_Comp_Model.xlsx`, and `payroll_draft.csv`.

### Synced Google Drive Mode (Option 2)
1. Point `config/paths.yaml` to `Starfall Data/input`, `Starfall Data/output`, and `Starfall Data/memory` inside your local Google Drive sync mount.
2. Drop updated files into `Starfall Data/input/` and run the agent locally. Results appear automatically in Drive.

### Chat Tool Sandbox Mode (Claude / ChatGPT)
1. Upload `starfall-agent-v1.0.zip` into the chat.
2. Ask the AI to unzip it, read `AGENTS.md`, and follow `skills/starfall-review/SKILL.md`.
3. Download the generated run outputs from the chat session.

### Deterministic Backend Alone (Fail-Safe)
If no AI tool is available or an AI fails, run:
```bash
python skills/starfall-review/scripts/run_model.py
```
The complete Excel model (live formulas), `payroll_draft.csv`, `exceptions.csv`, `change_report.md`, and `run_log.json` are still produced deterministically.

---

## 3. Replacing a Source File & Understanding STOP Messages

Sources are matched strictly by exact sheet names and column headers — never by filename.
- Always **remove the previous file** for that source before placing the replacement file in `data_folder`.
- If intake detects a missing required source, missing column/sheet (≥70% near-match), two candidates for the same source, missing folder, invalid policy, or missing Scopely rule label, the run **fails closed (`STOP`)**:
  - Writes `<results_folder>/<RUN_ID>/STOP.md` explaining the exact missing or conflicting item.
  - Produces **no workbook, payroll draft, or review report**.
  - Leaves the last valid run completely untouched.

---

## 4. The Human Decision Loop (Session Reviewer & Working Copies)

1. At the start of a new conversation, the agent runs `run_model.py --check --reset-operator`, displays an illustrative demo disclaimer, and registers the session reviewer once via `--operator "<name>"` (stored in `memory/session_operator.json`; in production, enforced via SSO/RBAC).
2. Review P1 items in `Agent_Review_Report.md` and `Starfall_Comp_Model.xlsx › Exceptions`.
3. State your decision directly (no need to repeat your name during the same conversation). The AI calls `record_decision.py` with the registered reviewer and exact quote. Any attempt to record a change under a different name during that session is rejected mechanically.
   - `CORRECT_VALUE` is validated against the same rules as input data (valid level, unique Employee ID, configured currency, valid date, etc.). Invalid values are stored as `INVALID` and never applied.
   - **Original source files in `input/` are never modified** (`RC-16` verifies unchanged SHA-256 hashes). Active decisions are applied in memory and exported as name-free adjusted working copies inside `output/<RUN_ID>/working_copies/`.
4. The AI reruns `run_model.py` through `render_report.py` and presents the engine-computed **Decision impact**.

---

## 5. Troubleshooting

| Symptom / Status | Meaning | Resolution |
|---|---|---|
| `STOP` (`STOP.md` created) | Missing folder, missing/ambiguous input source, missing required header/sheet, invalid policy/control key, or missing rule label in files 03/05/06 | Open `<run_folder>/STOP.md`, fix the input folder/file or config outside the run, and rerun. Never bypass STOP. |
| `CHECK FAILURES – DO NOT USE` | One or more independent reconciliations (`RC-01..RC-16`) failed | Do **not** distribute outputs. Inspect `run_log.json › reconciliation.results` and `Starfall_Comp_Model.xlsx › Reconciliation` to isolate the failing check. |
| `Code: MODIFIED` | One or more tracked files differ from `release_manifest.json` | Inspect `run_log.json › integrity.changed_files`. Restore clean release tag or, if change is authorized, follow change control and regenerate `release_manifest.json`. |
| `Pending human review` in report | Agent omitted a note or failed a mechanical validator check (`V1–V11`) | Do **not** edit `notes.json` to retry (one-pass rule). Review the exception directly in `Starfall_Comp_Model.xlsx › Exceptions` and check `notes_validated.json` for the validator reason. |
| `Recalc: NOT_AVAILABLE` (`RC-15: NOT RUN`) | LibreOffice (`soffice`) not found locally | Workbook formulas are still 100% live and calculate on open in Excel or Google Sheets. Install LibreOffice locally or verify `RC-15 PASS` in GitHub Actions CI. |
| `STOP: folder not found` (Drive mode) | Google Drive for desktop is paused/closed or mount path changed | Start Google Drive for desktop, confirm folder paths in `config/paths.yaml`, and rerun `--check`. |
| AI tool cannot run Python code | Chat interface lacks a code execution sandbox | Use a coding-capable AI tool (Antigravity, Claude with Code Execution, ChatGPT Code Interpreter, Gemini CLI, Codex) or run `run_model.py` locally. |

---

## 6. Where Every Rule & Parameter Lives

### Scopely-Defined Rules (Read Dynamically Every Run)
- **File 06 › `CEO Direction`:** Reporting Currency, Decision Horizon, `Range Midpoint - <Family>`, `<band> Range Factors`, `<Region> Rounding`, Minimum/Maximum Guardrail, Required Executive Output.
- **File 06 › `Finance Guardrails`:** FX Rates (`<CCY> per <Reporting>`), Cost Envelopes (Global, Country, Game Team), Controlled Reduction Scenario, Reconciliation Tolerance.
- **File 03 › `Plan Rules`:** Plan Year Start/End, Annual Bonus Weights & Min/Max Factors, Required Approval Status, Milestone Weights, Milestone Max Achievement, Service & Active Employment Requirements, Level Bonus & Milestone Targets.
- **File 05 › `Payroll Mapping`:** `(Country, Worker Type, Pay Frequency, Payment Code)` → Period, Cutoff, Payment Date, Payment Currency, Required Approval.

### Candidate-Defined Configuration (`config/`)
- `config/paths.yaml` — storage locations (`data_folder`, `results_folder`, `memory_folder`).
- `config/policies.yaml` — 5 non-safety policy defaults (`P1, P2, P3, P4, P6`) with strict allowlists.
- `config/controls.yaml` — `market_mapping` (A1), `worker_type_default` (A9), `owners`, `review_thresholds` (OUT), `agent` limits/forbidden phrases, `measurement`.

---

## 7. Maintenance Procedures

- **Changing a policy:** create branch `feature/policy-<id>` → edit `config/policies.yaml` → bump `policy_version` → update `docs/Design_Decisions.md` (status: Decided by `<owner>`, date) → run `pytest -q` → PR → merge → regenerate `release_manifest.json` → tag → new run.
- **Adding a city/market:** add row to `config/controls.yaml › market_mapping` + add rows to file 02 `Market Reference` → bump `controls_version` → add test → PR.
- **Adding a level or job family:** add to Scopely's files (`Plan Rules`, `CEO Direction`, `Market Reference`); no code edit needed → add fixture test.
- **Adding a country or payment code:** add to file 05 `Payroll Mapping` (+ `Finance Guardrails` FX/envelope if new currency/country) → add test.
- **Changing agent instructions:** edit `AGENTS.md` or `SKILL.md` → bump `agent_version` → run validator tests and one live AI run → log in `docs/AI_Use_Log.xlsx`.
- **Investigating a failure:** open `run_log.json` and `STOP.md`, reproduce with exact input hashes, write a failing regression test first, then fix.

---

## 8. 30-Minute Handover Walkthrough (Onboarding a Compensation Partner)

- **0–5 min:** Principle (*Python calculates, AI reviews, people decide*), folder layout, `HOW_TO_RUN.md`.
- **5–10 min:** Run `run_model.py --check` and one full review; read the chat summary and `Agent_Review_Report.md`.
- **10–18 min:** Open `Starfall_Comp_Model.xlsx`: walk through `Executive Summary`, `Assumptions` (color legend & origins), click live formulas in `Salary Ranges` and `Employee Calc`, inspect `Reconciliation` and `Cross-Check`.
- **18–24 min:** Demonstrate the human decision loop (`STF014 = P3` with approver name) and show `Decision impact` + unchanged source hashes (`RC-16`).
- **24–30 min:** Demonstrate replacing a file (`incentives_moonbound_approved.xlsx`), inspect `change_report.md`, and review change control (§7).

---

## 9. Next Sprint Roadmap (Priorities & Dependencies)

1. **Formalize candidate policies P1 & P2 with People + Finance** *(dependency: executive sign-off)* — lock approved values in `policies.yaml` and bump to `v2.0.0`.
2. **Signed payroll lock workflow** *(dependency: Payroll & Finance owner approval flow)* — track formal sign-offs per line and generate immutable export batches only after all required approvers sign.
3. **Expanded defect & multi-run evaluation** *(dependency: additional synthetic datasets)* — grow seeded-defect measurement beyond `n = 5` and benchmark repeated live AI runs across vendors (`n >= 10`) for validator pass rates.
4. **Enterprise production hardening** *(dependency: IT Security & Legal DPA)* — deploy inside company-managed cloud/AI environment with SSO, RBAC, centralized audit logs, and zero-retention AI endpoints.
5. **Governed read-only connectors (MCP)** *(dependency: Workday / Equity admin API governance)* — optional read-only HRIS intake and shared human-decisions ledger without granting write access to live payroll systems.
