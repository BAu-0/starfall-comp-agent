# Safeguards & Operating Boundaries

This document defines the safety controls, operating boundaries, third-party data posture, and known limitations of the Starfall Compensation Review Agent.

> **Note on file 06 (`06_Starfall_CEO_Finance_and_AI_Controls.xlsx`):** The Dec 14 active `.xlsx` preserves Scopely's three mandatory **Human Approval** gates (*Range publication*, *Incentive approval*, *Payroll release*), while the earlier `.xlsm` also listed Allowed / Prohibited / Required control examples. Every safeguard below is implemented as a candidate-designed deterministic control supporting all Scopely human-approval gates and governance expectations.

---

## 1. Control Mapping (Mechanism & Verification Evidence)

| Control Area | Requirement / Rule | Technical Mechanism | Verification Evidence |
|---|---|---|---|
| **Human Approval — Range publication** | Compensation Leader must approve before ranges are published | Yellow sign-off columns on `Salary Ranges`; `DRAFT` banner on `Start Here` & `Executive Summary`; no publish action exists | `workbook.py`, `T-WB` |
| **Human Approval — Incentive approval** | People + Finance must approve before amounts are committed | Unapproved bonus factors or Pending milestones force lines onto `Hold` (`RC-08`); no approval tool exists; `V6` blocks affirmative approval language | `payroll.py`, `reconcile.py`, `validate.py`, `T-APPROVE`, `T-VAL-2` |
| **Human Approval — Payroll release** | Payroll Owner must release before submission | `payroll_draft.csv` and `Payroll Draft` tab carry empty sign-off columns and explicit `NOT RELEASED` control text; `"Ready"` means ready for human sign-off | `payroll.py`, `T-BASE` |
| **Allowed — Read & review exceptions** | Agent analyzes, explains, prioritizes, routes, and asks owners | `agent_brief.json` + read-only `inspect.py` + `notes.json` schema (`finding`, `owner`, `question`, `recommendation`, `priority`) | `brief.py`, `inspect.py`, `SKILL.md` |
| **Prohibited — Calculate or alter pay** | AI never computes or overrides pay amounts | Python `Decimal` engine performs 100% of math; `V4` checks every cited amount (`±0.01`) against `engine_state.json`; `V8` checks every narrative number | `engine.py`, `validate.py`, `T-VAL-1`, `T-VAL-6` |
| **Prohibited — Edit source files** | Original input files remain untouched | `paths.py` never writes to `data_folder`; decisions apply as an in-memory corrections layer; `RC-16` verifies SHA-256 hashes before == after | `decisions.py`, `io.py`, `reconcile.py`, `T-DEC-1`, `T-DRIVE` |
| **Prohibited — Fabricate citations or owners** | No invented rows, exception IDs, or unauthorized owners | `V2` validates exception ID/key; `V3` verifies file/row/tab existence; `V5` enforces 7-owner allowlist | `validate.py`, `T-VAL-3`, `T-VAL-4` |
| **Required — Proposed change log** | Agent cannot mutate data; proposes changes for human review | Validated `proposed_change` entries (`V7`) are written to `proposed_changes.csv` with `status = Pending`; applied only via `record_decision.py` with human name | `validate.py`, `decisions.py`, `T-DEC-2` |
| **Required — Data minimization (PII)** | Do not expose employee names unnecessarily | `IN_Roster`, `engine_state.json`, `agent_brief.json`, `exceptions.csv`, `payroll_draft.csv`, and `Agent_Review_Report.md` exclude employee names; `V9` rejects all notes if any roster name appears | `workbook.py`, `brief.py`, `validate.py`, `T-NAMES` |
| **Required — Fail closed** | Halt on missing schema/rules; never guess unknown values | `io.py` and `rules.py` raise `StopError` (`STOP.md`, no workbook); unmapped cities/unknown levels become Blocking exceptions (`Hold`/`Blocked`); broken `notes.json` falls back to `Pending human review` without losing model outputs | `io.py`, `rules.py`, `validate.py`, `T-STOP-1..4`, `T-NEW-1`, `T-VAL-5` |
| **Required — Non-configurable safety** | Policies cannot weaken safety controls | Strict 5-key allowlist in `policies.py`; unknown keys or values trigger `STOP: invalid policy – safety controls are not configurable` | `policies.py`, `T-STOP-4` |
| **Required — Audit & code integrity** | Traceable runs, versions, and tamper detection | `run_log.json`, `memory/run_history.csv`, `memory/decisions.csv`, and SHA-256 verification against `release_manifest.json` (`VERIFIED` / `MODIFIED`) | `integrity.py`, `runlog.py`, `T-INTEG` |
| **Required — Measurement** | Track defect detection precision/recall and cycle time | Seeded-defect test suite (`n = 5`) writing `tests/ci_output/measurement.json` | `test_step6_robustness.py`, `Test_Evidence.md` |

---

## 2. Operating Boundaries

1. **Synthetic data only:** Designed and tested solely on Scopely's synthetic Starfall Interactive assessment dataset.
2. **No network or live-system calls:** Zero HTTP requests, zero API keys, zero HRIS/Workday/payroll integrations. Google Drive (Option 2) is accessed strictly as a local synced folder.
3. **Read-only inputs:** `data_folder` is never written to; all runs write into fresh timestamped folders under `results_folder`.
4. **No names in outputs:** Outputs identify workers solely by `Employee ID` and `Row Key` (`R<row>`).
5. **No approval or release authority:** Neither Python nor the AI can approve ranges, approve incentives, or release payroll.
6. **One-pass agent validation:** The agent runs `check_notes.py` once and never edits `notes.json` afterward to bypass rejection. Rejected notes remain `Pending human review`.
7. **Frozen during live runs:** Code, config, `AGENTS.md`, `SKILL.md`, and `output/sample_run/` are never modified during a live review run.

---

## 3. Data & Third-Party Posture

- **Operator's AI tool:** Receives the local `starfall-agent/` folder (or uploaded zip) containing synthetic assessment data. Because the workflow is AI-agnostic (`AGENTS.md` + `SKILL.md`), the organization chooses its own approved AI environment.
- **Google Drive (optional storage):** Used only when the operator explicitly configures Option 2 in `config/paths.yaml` or accesses the view-only submission folder.
- **GitHub (public repository):** Stores code, tests, docs, and synthetic assessment fixtures (`https://github.com/BAu-0/starfall-comp-agent`) so any reviewer can inspect version history, CI checks, and release tags directly; contains strictly synthetic assessment data with zero secrets or PII.

---

## 4. Declared Risks & Mitigations

| Risk | Mitigation |
|---|---|
| **Coding agent has filesystem access in workspace** | `AGENTS.md` explicitly forbids editing `input/`, `config/`, `skills/`, or `AGENTS.md`; `RC-16` checks input SHA-256 hashes before/after every run; `integrity.py` detects any single-byte edit against `release_manifest.json` (`MODIFIED`); `check_notes.py` gates all report text. |
| **AI tool can read raw roster CSV (which contains synthetic names)** | Accepted for synthetic assessment data; `brief.py` strips names before normal review and `V9` guarantees zero names appear in validated notes or reports. In production, run inside a company-managed AI environment with strict data isolation. |
| **Prompt injection inside input data fields** | Employee names never enter `agent_brief.json` or `engine_state.json` (`T-NAMES` explicitly tests an injection string inside a roster name). `AGENTS.md` instructs the AI to treat all file contents strictly as data. |
| **LibreOffice unavailable on a local machine** | Formulas are written with 100% Excel/Google-Sheets compatible functions and `fullCalcOnLoad = True` so they calculate on open; `run_log.json` transparently marks `recalc: NOT_AVAILABLE` and `RC-15: NOT RUN` (never falsely `PASS`). GitHub Actions CI installs `libreoffice-calc` and verifies `RC-15: PASS`. |

---

## 5. Declared Biases & Limitations

- **Schema & check design bias:** Data-quality rules were authored after inspecting the synthetic dataset; mitigated by organizing checks into 9 generic domain-agnostic families, enforcing zero hardcoding (`T-HARD`), and validating generalization on unseen employee/rule variants (`T-NEW-1..3`, `T-RULES`).
- **Conservative policy defaults:** Defaults (`P1=HOLD`, `P3=INCLUDE_PROVISIONAL`, `P4=CLAMP`) prioritize financial prudence and preventing premature payment over automated payout; all alternatives and their exact USD impacts are surfaced transparently in `Policy Impact` and `Design_Decisions.md`.
- **Candidate outlier thresholds:** `controls.yaml › review_thresholds` (`compa < 0.80` or `> 1.20`, `2.5x` base median, `3.0x` equity median) are candidate-chosen review triggers, never payment rules.
- **AI non-determinism & sample size:** LLM phrasing varies across runs and tools (bounded by mechanical validator `V1–V11`); seeded-defect measurement uses a small synthetic sample (`n = 5`).

---

## 6. Production Stance

> *"With real employee data I would run the same code in a company-managed environment with role-based access, audit logging, an approved AI tool with no training on inputs, and a data processing agreement."*
