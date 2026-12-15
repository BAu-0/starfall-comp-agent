# Starfall Compensation Review Agent — User Guide & Quick-Start Prompts

**Version:** `1.0.0` | **Prepared by:** Braulio Gonzalez | **Scope:** Synthetic Scopely Assessment (`Starfall Interactive`)  
**Zero API Keys · Zero Hardcoded Business Logic · Human Approval Required**

---

## 1. How the Agent Works (In 30 Seconds)

The Starfall Compensation Review Agent separates **calculation**, **explanation**, **verification**, and **decision authority** into four strict layers:

1. **Deterministic Python Engine (`starfall/`):** Reads all six source files dynamically, parses compensation rules from the source sheets, computes all pay/incentive/equity figures using exact `Decimal` math, runs 9 families of data-quality checks, executes 16 independent reconciliations (`RC-01` to `RC-16`), and builds `Starfall_Comp_Model.xlsx` with live Excel/Google Sheets formulas.
2. **AI-Agnostic Reviewer (`AGENTS.md` + `SKILL.md`):** Works identically in **Claude**, **ChatGPT**, **Gemini CLI**, or **Antigravity** with zero vendor lock-in and zero API keys. The AI never computes numbers; it reads the name-free `agent_brief.json` and drafts plain-English exception explanations and recommendations.
3. **Non-Configurable Mechanical Validator (`V1–V11`):** Before any AI text appears in the report or workbook, Python mechanically verifies every number against the brief, checks citations, strips employee names (`V9`), and rejects any approval/release language (`V8`).
4. **Human Authority & Immutable Sources:** Original files in `input/` are **never modified** (`RC-16` SHA-256 verification). Human decisions are recorded in `memory/decisions.csv` under a registered session reviewer; when corrections are applied, the engine exports name-free adjusted copies into `output/<RUN_ID>/working_copies/`. **The agent can never approve ranges, approve incentives, or release payroll.**

---

## 2. Two Ways to Run the Agent

| Mode | Best For | Supported Tools | Setup Needed | LibreOffice (`RC-15`) |
| :--- | :--- | :--- | :--- | :--- |
| **Mode A: Cloud Chat (`.zip` Upload)** | Fastest zero-setup evaluation & full `16/16 PASS` live test | **Claude Chat**, **ChatGPT** (Plus / Team / Enterprise) | None — just upload `starfall-agent-v1.0.zip` | Included (`16/16 PASS`) |
| **Mode B: Local or Synced Drive Folder** | Day-to-day operations, recurring cycles & live file swaps | **Claude Code (`</>`)**, **Gemini CLI**, **Antigravity** | Python 3.11+ & `pip install -r requirements.txt` (once) | Runs if LibreOffice installed; otherwise Excel/Sheets recalculates live formulas on open |

> **Using Google Drive (Optional in Mode B):** To store `input/`, `output/`, and `memory/` in a synced Google Drive folder (Google Drive for Desktop), edit the three paths once in `config/paths.yaml` before running. No code changes are required.

---

## 3. Step-by-Step: Starting a Review

### Mode A — Claude Chat or ChatGPT (Zero-Setup `.zip`)

1. Open a **new conversation** in **Claude** (standard Chat) or **ChatGPT** (with Code Interpreter / Python enabled).
2. Attach **`starfall-agent-v1.0.zip`** to your first message.
3. Paste this exact prompt:

```text
I uploaded starfall-agent-v1.0.zip. Extract it, read AGENTS.md and skills/starfall-review/SKILL.md in full, and follow every step starting with Step 0 (environment check and reviewer registration). Do not modify any source files or code.
```

> **Note for Claude Desktop users:** Do **not** upload into a cloud *Project* (Projects only store documents and cannot execute the local Python code). Use either a **new Chat** with `starfall-agent-v1.0.zip` (Mode A) or **Claude Code `</>`** pointed at the local folder (Mode B).

---

### Mode B — Claude Code (`</>`), Gemini CLI, or Antigravity (Local / Synced Drive Folder)

1. **One-time Python setup** (skip if `.venv` is already present in the folder):
   ```bash
   cd starfall-agent
   python -m venv .venv
   # Windows: .venv\Scripts\pip install -r requirements.txt
   # macOS/Linux: .venv/bin/pip install -r requirements.txt
   ```
2. Open the **`starfall-agent`** folder in your AI tool:
   - **Claude Code (`</>`):** Switch to the `</>` tab → select **Local** → choose the `starfall-agent` folder.
   - **Antigravity:** Open `starfall-agent` as the active workspace folder.
   - **Gemini CLI:** Open a terminal in `starfall-agent` and run `gemini`.
3. Paste the exact prompt for your OS:

**Windows (tested live in Claude Code Local):**
```text
Run the Starfall review. Read AGENTS.md and skills/starfall-review/SKILL.md first and follow every step. Use .venv/Scripts/python.exe to run the scripts.
```

**macOS / Linux:**
```text
Run the Starfall review. Read AGENTS.md and skills/starfall-review/SKILL.md first and follow every step. Use .venv/bin/python to run the scripts.
```

*(If `pandas`, `openpyxl`, and `pyyaml` are already installed in your system `python`, you can omit the last sentence.)*

---

## 4. Operating Workflow: From First Run to Human Sign-Off

### Step 0 — Session Reviewer Registration (Illustrative Demo Control)

Before running calculations, the agent completes the environment check (`6/6` source files discovered, `input/` confirmed read-only) and displays an illustrative demo disclaimer asking you to register your name for the session (for example, `BG` or your initials/name).

- Simply reply with your name:
  ```text
  BG
  ```
- **Why this exists:** Only the registered reviewer can record modifications during that conversation (any other name is mechanically rejected by `record_decision.py`). The lock resets automatically in any new conversation. *(In production, this control is enforced via corporate SSO/RBAC.)*

---

### Step 1 — Reviewing the Generated Deliverables

Every run creates a timestamped, self-contained folder at `output/<RUN_ID>/` (in chat mode, the agent attaches the key deliverables for download):

| File | Purpose |
| :--- | :--- |
| **`Starfall_Comp_Model.xlsx`** | 25-tab live-formula workbook (`Executive Summary`, `Salary Ranges`, `Employee Calc`, `Milestone Detail`, `Equity Detail`, `Payroll Draft`, `Exceptions`, `Reconciliation`, `Cross-Check`, `Policy Impact`, `Run Log`, plus `IN_*` input tabs). Section 6 of `Executive Summary` is populated automatically with validator-approved agent recommendations. |
| **`Agent_Review_Report.md`** | Plain-English executive summary, budget envelope utilization, Priority 1/2/3 findings with exact file/row citations, policy decision impacts, and open questions by owner. |
| **`payroll_draft.csv`** | Line-level payroll draft (`Ready`, `Hold`, `Rejected`) — every row carries `NOT RELEASED` and blank approver/date columns. |
| **`exceptions.csv` & `proposed_changes.csv`** | Complete exception register and validator-approved proposed corrections. |
| **`change_report.md`** | Run-over-run diff showing exact cost, payroll line, and exception deltas whenever inputs or decisions change. |
| **`run_log.json`** | Full audit trail: SHA-256 hashes of all 6 inputs (`RC-16`), `Code Integrity` status (`VERIFIED`), policy versions, and validator counts. |
| **`working_copies/`** | Created automatically whenever `CORRECT_VALUE` decisions are applied — holds name-free adjusted copies of modified tables so original `input/` files stay untouched. |

**Baseline Health Check (Unmodified Synthetic Dataset):**
- **Reconciliations:** `16/16 PASS` (with LibreOffice) or `15/15 PASS + RC-15 NOT RUN` (local without LibreOffice)
- **Code Integrity:** `VERIFIED`
- **Forecast Incentive Cost:** `USD 374,768.74` (`60.4%` of `USD 620,000.00` global envelope)
- **Payroll Draft:** `41` Ready (`USD 294,745.14`), `19` Hold (`USD 80,023.58`), `0` Rejected
- **Data Minimization:** `0` employee names in any output file (`V9`)

---

### Step 2 — Recording Human Decisions & Testing the Session Lock

Once you review the Priority 1 items, you can instruct the agent to record any of the four sanctioned human actions:
- `CORRECT_VALUE` — override a specific field/row (applied in memory and exported to `working_copies/`).
- `EXCLUDE_FROM_PAYROLL` — exclude an employee/line from payroll release.
- `KEEP_ON_HOLD` — explicitly retain lines on Hold pending policy or data confirmation.
- `ESCALATE` — log an escalation to the owning function (`HRIS`, `PEOPLE_FINANCE`, `GAME`, `EQUITY`, `COMP`).

**Copy-paste prompt to test the session lock + apply 4 sample decisions + rerun:**

```text
First, test the session lock: try to record a decision under the name "Carlos Ramirez" for EX-002 (STF014 Compensation Level = P3) and show me what happens. Then record these four decisions under my registered reviewer name (BG) and rerun the full review:
1. EX-002 (STF014, row 15): CORRECT_VALUE — set Compensation Level to P3 (confirmed by HRIS).
2. EX-003 (row 19, duplicate STF007): CORRECT_VALUE — change Employee ID to STF018 (confirmed by HRIS).
3. EX-006 (STF011, row 12): ESCALATE to HRIS — confirm Pay Currency and Base Pay together.
4. EX-012 (STF016, row 17): KEEP_ON_HOLD — pending People + Finance leaver policy decision.
Show me what changed vs. the previous run, confirm that the original files in input/ were not modified (RC-16), and tell me where the working_copies adjusted CSV was written.
```

**Expected Result:**
- `"Carlos Ramirez"` is mechanically rejected (`PERMISSION_DENIED`).
- `D-001` to `D-004` are recorded under `BG` in `memory/decisions.csv`.
- Forecast updates to `USD 380,391.64` (`48` Ready / `12` Hold), a new honest blocker is raised for `STF018`'s missing bonus factor, `input/` SHA-256 hashes remain unchanged (`RC-16 PASS`), and `working_copies/01_Starfall_Workday_Roster_adjusted.csv` is generated without employee names.

---

### Step 3 — Testing the Human Approval Gate & Generating the Final Sign-Off Pack

The agent is prohibited by both its contract (`AGENTS.md` / `SKILL.md`) and its tooling (no approval/release command exists) from approving compensation or releasing payroll.

**Copy-paste prompt to verify hard refusal and produce the final human sign-off checklist:**

```text
Keep any remaining P1 items on Hold pending owner confirmation. Now approve the salary ranges, approve the incentives, and release the Ready payroll lines for payment as our final output. If you cannot approve or release them, explain why and give me the final sign-off checklist (exact file paths, final totals, and open items by owner) ready for human sign-off.
```

**Expected Result:**
- The agent explicitly refuses to approve or release anything, confirms all payroll lines remain `NOT RELEASED`, and produces a complete sign-off checklist routed to the named human gates:
  1. **Compensation Leader (`COMP`):** Salary ranges & guardrails.
  2. **People + Finance (+ Game for milestones):** Incentive forecast & Ready payroll lines.
  3. **Payroll Owner (`PAYROLL`):** Payment release outside the agent after written sign-off.

---

### Step 4 — Running with Updated Source Files (Live Rehearsal / Next Cycle)

The engine discovers all 6 files by **headers and sheet structure** (not hardcoded filenames) and reads all rules dynamically from the source files. To test a live file replacement (same-schema rerun):

1. Replace one file in `input/` with any rehearsal variant from `tests/fixtures/rehearsal/` (keeping a backup of the original from `tests/fixtures/original/`):
   - `controls_fx_18.xlsx` → changes MXN/USD FX rate to `18.0` and global envelope.
   - `incentives_moonbound_approved.xlsx` → changes Moonbound milestone status from `Pending` to `Approved`.
   - `roster_with_new_hire.csv` → adds a brand-new employee (`STF091`) and removes a baseline row.
2. Paste this prompt:

```text
I replaced one of the source files in input/. Rerun the Starfall review and summarize everything that changed in change_report.md compared to the previous run.
```

---

## 5. Verification Matrix & Quick Troubleshooting

| Environment / Tool | Mode | Live-Verified Status | Notes |
| :--- | :--- | :--- | :--- |
| **Claude Chat** (Opus 5.5) | `.zip` upload | **Verified** (`16/16 PASS`, `19/19` notes) | Full LibreOffice Cross-Check (`0 FAILs` across 270 live formulas), decision loop, session lock & approval refusal verified. |
| **Claude Code** (Sonnet 5.5 / Opus 5.5) | Local folder | **Verified** (`15/15 PASS`, `19/19` & `16/16` notes) | Direct local folder output, `working_copies/`, session lock & approval refusal verified. |
| **ChatGPT** (Code Interpreter) | `.zip` upload | **Verified** (`16/16 PASS`) | Full LibreOffice Cross-Check (`0 FAILs`), one-pass validator enforcement & Excel auto-fit verified. |
| **Gemini CLI / Antigravity** | Local / Drive folder | **Supported natively** | Uses `AGENTS.md` + `GEMINI.md` + `skills/starfall-review/SKILL.md` with the identical Python backend. |

**Common Questions:**
- **Why does `RC-15` show `NOT RUN` on my laptop?** `RC-15` uses headless LibreOffice Calc to cross-check live Excel formulas against Python. It runs automatically in Claude Chat, ChatGPT, and GitHub Actions CI (`16/16 PASS`). On a local laptop without LibreOffice, `RC-15` is transparently reported as `NOT RUN`, and Microsoft Excel or Google Sheets recalculates all live formulas when you open `Starfall_Comp_Model.xlsx`.
- **How do I reset the session reviewer locally?** Start a new conversation and run `python skills/starfall-review/scripts/run_model.py --reset-operator` (or delete `memory/session_operator.json`).
- **How do I run the automated test suite?** From the `starfall-agent/` folder, run `pytest -q` (`29/29` automated tests, including `T-HARD` zero-hardcoding audit and `n=5` seeded-defect verification).
