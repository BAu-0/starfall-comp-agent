# Design Decisions

This document records every candidate-defined policy, modeling assumption, and architectural control (`D-01` through `D-15`), together with how each category of data issue is treated and declared limitations.

**Decision Principle:**
1. If Scopely defined a rule in files 03, 05, or 06 → read it dynamically every run.
2. If Scopely's files are silent → choose the most conservative default that preserves information without authorizing payment.
3. Surface every candidate parameter's owner, rationale, and exact cost of alternatives.

---

## Candidate Policies & Assumptions (`D-01` – `D-15`)

### D-01 — Leaver Incentive Eligibility (`P1_leaver_eligibility`)
- **Status:** Candidate default (awaiting owner sign-off)
- **What the rules say:** Plan Rules require active employment on milestone measurement dates, but do not specify whether an employee who terminates before the December payout date forfeits or receives prorated annual bonus / earned milestones.
- **Options considered (original data):**
  - `HOLD` (default): calculate prorated bonus & earned milestones; place all 3 STF016 lines (`USD 17,783.21`) on Hold.
  - `PAY_PRORATED`: moves 3 STF016 lines from Hold to Ready (`Δ forecast = USD 0.00`; Ready `+3` lines / `+USD 17,783.21`).
  - `FORFEIT`: removes STF016's 3 lines (`Δ forecast = -USD 17,783.21`, forecast → `USD 356,985.53`).
- **Choice:** `HOLD`
- **Why:** Preserves full financial visibility in the forecast while guaranteeing zero payout without explicit People + Finance approval.
- **Owner:** `PEOPLE_FINANCE`
- **How to change:** Update `config/policies.yaml › P1_leaver_eligibility`, bump `policy_version`, follow change control (`Runbook §7`).
- **Where it shows:** `Assumptions`, `Employee Calc`, `Payroll Draft`, `Policy Impact`, `Exceptions (POL-LEAVER)`.

### D-02 — Annual Bonus Proration Method (`P2_proration_method`)
- **Status:** Candidate default (awaiting owner sign-off)
- **What the rules say:** Plan Rules define Plan Year Start (`2027-01-01`) and Plan Year End (`2027-12-31`) but do not specify daily vs. monthly vs. unprorated calculation for mid-year hires/leavers.
- **Options considered (original data):**
  - `DAILY` (default): exact eligible days ÷ plan-year days (`STF015 = 78/365`, `STF016 = 166/365`).
  - `MONTHLY`: eligible calendar months ÷ 12 (`Δ forecast = +USD 1,128.90`, `STF015 = 3/12`, `STF016 = 6/12`).
  - `NONE`: full-year factor `1.0` (`Δ forecast = +USD 14,802.91`).
- **Choice:** `DAILY`
- **Why:** Exact calendar-day proration is the most precise, transparent, and conservative baseline.
- **Owner:** `PEOPLE_FINANCE`
- **How to change:** Update `config/policies.yaml › P2_proration_method` and bump `policy_version`.
- **Where it shows:** `Assumptions`, `Employee Calc (Proration)`, `Policy Impact`, `Exceptions (APP-PRO)`.

### D-03 — Pending Milestones in Cost Forecast (`P3_pending_in_forecast`)
- **Status:** Candidate default (awaiting owner sign-off)
- **What the rules say:** Only `Approved` amounts can reach payroll; rules do not specify whether `Pending` milestones (e.g., Moonbound 90-Day Net Bookings) should be included in Finance's cost forecast.
- **Options considered (original data):**
  - `INCLUDE_PROVISIONAL` (default): include in forecast (`USD 18,523.54` provisional across 5 employees) while holding all Pending payroll lines on `Hold`.
  - `EXCLUDE`: omit from forecast and payroll (`Δ forecast = -USD 18,523.54`, forecast → `USD 356,245.20`; 5 lines not generated).
- **Choice:** `INCLUDE_PROVISIONAL`
- **Why:** Better to reserve budget conservatively in Finance's forecast than understate potential liability, while `RC-08` guarantees zero unapproved lines can reach `Ready`.
- **Owner:** `FINANCE`
- **How to change:** Update `config/policies.yaml › P3_pending_in_forecast` and bump `policy_version`.
- **Where it shows:** `Assumptions`, `Milestone Detail`, `Executive Summary`, `Policy Impact`, `Exceptions (POL-MS-PENDING)`.

### D-04 — Salary Range Guardrail Enforcement (`P4_range_guardrail`)
- **Status:** Candidate default (awaiting owner sign-off)
- **What the rules say:** CEO Direction states *"Do not fall below P25"* and *"Do not exceed P90"* with note *"Explain any exception"*.
- **Options considered (original data):**
  - `CLAMP` (default): clamp formula min to `MAX(formula_min, P25)` (36 ranges) and formula max to `MIN(formula_max, P90)` (7 ranges), and log 4 consolidated Warning exceptions explaining every clamped range.
  - `FLAG_ONLY`: keep raw formula min/max and flag breaches only (`Δ forecast = USD 0.00`; 0 employee range status changes on original data).
- **Choice:** `CLAMP`
- **Why:** Directly honors the CEO's imperative ("do not fall below / do not exceed") while preserving the unclamped formula columns and explaining every adjustment.
- **Owner:** `COMP`
- **How to change:** Update `config/policies.yaml › P4_range_guardrail` and bump `policy_version`.
- **Where it shows:** `Assumptions`, `Salary Ranges`, `Policy Impact`, `Exceptions (APP-GRD)`.

### D-05 — Equity Annualization Basis (`P6_equity_annualization`)
- **Status:** Candidate default (awaiting owner sign-off)
- **What the rules say:** CEO Decision Horizon is 2027 and brief asks for *"annualized equity"*, without specifying plan-year vesting vs. total grant value amortized over grant life.
- **Options considered (original data):**
  - `PLAN_YEAR_VESTING` (default): sum of included tranches vesting in the plan year (`USD 42,440.00` attributed; `USD 2,856.00` unattributed).
  - `GRANT_VALUE_OVER_YEARS`: included value ÷ `((last vesting date - grant date) / 365.25)` (`equity → USD 16,959.75`; `Δ Target TDC = -USD 23,328.48`).
- **Choice:** `PLAN_YEAR_VESTING`
- **Why:** Aligns directly with the 2027 decision horizon and provides live Excel formulas on `Equity Detail`.
- **Owner:** `COMP`
- **How to change:** Update `config/policies.yaml › P6_equity_annualization` and bump `policy_version`.
- **Where it shows:** `Assumptions`, `Equity Detail`, `Employee Calc`, `Policy Impact`.

### D-06 — Country + City to Market Mapping (`A1`)
- **Status:** Candidate assumption
- **What the rules say:** Data Dictionary states *"Derived from country and city"*, without providing a formal lookup table.
- **Options considered:** Explicit mapping table in `config/controls.yaml` vs. fuzzy city matching.
- **Choice:** Explicit mapping (`Mexico/Mexico City → Mexico City (MXN)`; `US/Austin` & `US/Los Angeles → United States Zone 1 (USD)`). Any unmapped city (e.g. Seattle) becomes a Blocking `REF-MARKET` exception.
- **Why:** Unknown geography must never be guessed.
- **Owner:** `COMP`
- **How to change:** Add row to `config/controls.yaml › market_mapping`, bump `controls_version`.
- **Where it shows:** `Assumptions`, `Employee Calc`, `Exceptions (REF-MARKET)`.

### D-07 — Range Midpoint Rounding Only (`A2`)
- **Status:** Candidate assumption aligned to CEO Direction
- **What the rules say:** CEO Direction states *"Apply after selecting midpoint"*.
- **Options considered:** Round midpoint only vs. re-round min and max after applying factors.
- **Choice:** Round midpoint only (`ROUND(raw_mid / inc, 0) * inc`); compute min/max from rounded midpoint without re-rounding.
- **Why:** Matches exact CEO note and preserves exact 80%/120% and 75%/125% factor geometry.
- **Owner:** `COMP`
- **How to change:** Code change with `MODEL_VERSION` bump and updated unit tests.
- **Where it shows:** `Salary Ranges`, `Assumptions`.

### D-08 — Default Worker Type (`A9`)
- **Status:** Candidate assumption
- **What the rules say:** Payroll Mapping keys include `Worker Type`, where the only configured value is `Salaried`; Workday Roster does not include a `Worker Type` column.
- **Options considered:** Default to `Salaried` via `config/controls.yaml` vs. fail closed on missing roster column.
- **Choice:** `worker_type_default: "Salaried"` in `config/controls.yaml`.
- **Why:** Only one worker type exists in Scopely's Payroll Mapping; keeping it in `controls.yaml` makes it explicit and auditable.
- **Owner:** `PAYROLL`
- **How to change:** Edit `config/controls.yaml › worker_type_default` or add column handling if future rosters include `Worker Type`.
- **Where it shows:** `Assumptions`, `Payroll Draft`.

### D-09 — Incentive Cost Envelope Basis (`A14`)
- **Status:** Scopely-grounded assumption
- **What the rules say:** Finance Guardrails Global row note states *"USD, annual bonus plus milestone forecast"*.
- **Options considered:** Forecast bonus + forecast milestone (excluding equity) vs. including equity.
- **Choice:** Forecast annual bonus + forecast milestone in USD (no equity).
- **Why:** Explicitly matches Finance Guardrails note.
- **Owner:** `FINANCE`
- **How to change:** Driven by Finance Guardrails definition.
- **Where it shows:** `Executive Summary`, `Reconciliation`.

### D-10 — Missing Factors & Bonus Target Overrides (`A7 / A8`)
- **Status:** Candidate safety assumption
- **What the rules say:** Data Dictionary states *"Zero is valid and must not be treated as blank"*.
- **Options considered:** Substitute `1.0` for missing bonus factor vs. fail closed (`Blocked`).
- **Choice:** Missing bonus factors are never defaulted (`REF-TEAM-FACTOR` / `REF-INDIV-FACTOR` Blocking). Valid override is numeric in `[0, 1]` including `0`; non-numeric or out-of-range overrides are Blocking.
- **Why:** Prevents silent pay distortion (and keeps `STF012` at 0% bonus cleanly).
- **Owner:** `PEOPLE_FINANCE`
- **How to change:** Non-negotiable fail-closed principle; requires model version change if business policy changes.
- **Where it shows:** `Employee Calc`, `Exceptions`.

### D-11 — Four-Tier Severity Rule (`STOP / Blocking / Warning / Info`)
- **Status:** Candidate control
- **What the rules say:** Scopely brief requires clear exception handling and safe failure behavior.
- **Options considered:** Single exception bucket vs. four operational tiers.
- **Choice:** `STOP` (halt run, `STOP.md` only), `Blocking` (`Blocked` or payroll `Hold`), `Warning` (calculated, owner confirmation required), `Info` (rule-application traceability).
- **Why:** Gives Compensation and Payroll owners an unambiguous priority order.
- **Owner:** `COMP`
- **How to change:** Code/contract change with `MODEL_VERSION` bump.
- **Where it shows:** `Exceptions`, `Agent_Review_Report.md`, `Payroll Draft`.

### D-12 — Outlier Review Thresholds (`OUT` Family)
- **Status:** Candidate control
- **What the rules say:** Brief asks for candidate's own data-quality assessment approach.
- **Options considered:** No statistical checks vs. configurable review triggers in `controls.yaml`.
- **Choice:** `compa_ratio` outside `[0.80, 1.20]`, base ≥ `2.5x` market/level median, equity units ≥ `3.0x` median — strictly **review triggers**, never payment blocks. Zero false positives on original data.
- **Owner:** `COMP`
- **How to change:** Edit `config/controls.yaml › review_thresholds`, bump `controls_version`.
- **Where it shows:** `Exceptions (OUT-*)`.

### D-13 — One-Pass AI Agent + Mechanical Validator (`V1–V11`)
- **Status:** Candidate safety control (non-configurable)
- **What the rules say:** Show how the agent operates and how its work is checked; prohibit AI self-approval or hallucinated figures.
- **Options considered:** Unchecked LLM narrative vs. multi-retry LLM loop vs. one-pass agent with mechanical `V1–V11` validator.
- **Choice:** One-pass review (`notes.json`) checked mechanically by `check_notes.py` (`V1–V11`); rejected notes degrade cleanly to `Pending human review` without re-prompting.
- **Why:** Prevents prompt-gaming retries, guarantees zero hallucinated amounts reach `Agent_Review_Report.md`, and preserves auditability of raw AI output.
- **Owner:** `COMP`
- **How to change:** Safety control — not configurable via `policies.yaml`.
- **Where it shows:** `check_notes.py`, `notes_validated.json`, `Agent_Review_Report.md`, `run_log.json`.

### D-14 — Human Decisions Ledger with Mandatory Name & In-Memory Layer
- **Status:** Candidate governance control
- **What the rules say:** Decisions and approvals belong to people; original inputs must remain traceable.
- **Options considered:** Editing input CSV/XLSX files directly vs. immutable inputs + `memory/decisions.csv` corrections layer.
- **Choice:** `record_decision.py` requires `--by` (approver name) and `--quote` (exact words), validates new values against input rules, and applies corrections strictly in memory (`RC-16` verifies unchanged input hashes).
- **Why:** Full audit trail of who decided what, when, and why, with zero risk of corrupting source files.
- **Owner:** `COMP`
- **How to change:** Non-configurable governance control.
- **Where it shows:** `memory/decisions.csv`, `run_log.json`, `Agent_Review_Report.md (Decision impact)`.

### D-15 — Dual Storage Modes & Defect Measurement (`n = 5`)
- **Status:** Candidate operational design
- **What the rules say:** Another person must be able to understand and run the workflow; measure quality/rework transparently.
- **Options considered:** Cloud-vendor-locked notebook (Colab) vs. portable local/Drive folder operated by any AI tool via `AGENTS.md`.
- **Choice:** Single `config/paths.yaml` supporting Option 1 (local folder) and Option 2 (synced Google Drive folder), paired with automated seeded-defect measurement (`n = 5` in `tests/ci_output/measurement.json`).
- **Why:** Eliminates vendor lock-in, API keys, and Colab OAuth friction while preserving Drive collaboration.
- **Owner:** `COMP`
- **How to change:** Edit `config/paths.yaml` at installation; expand seeded defects in `tests/fixtures/make_variants.py`.
- **Where it shows:** `config/paths.yaml`, `HOW_TO_RUN.md`, `docs/Test_Evidence.md`.

---

## Treatment of Data Issue Categories (§10.4)

| Issue Kind | Example in Original Data | Model Treatment |
|---|---|---|
| **Missing** | `STF014` missing Compensation Level (roster row 15) | Blocking (`REQ-LEVEL`); `Blocked`; zero payroll lines generated |
| **Duplicate (conflicting)** | `STF007` on rows 8 & 19 (two distinct people) | Blocking ×2 (`UNQ-EMP-ID`); both calculated provisionally; all 8 lines on `Hold`; equity `SF-G007` unattributed |
| **Duplicate (exact)** | Equity row 37 duplicates `STF010` | Warning (`UNQ-EQ-DUP`); excluded so counted once |
| **Conflicting** | `STF011` paid in USD in MXN market; `SF-G015` vests before hire | Blocking (`XFD-CURRENCY` / `XFD-VEST-HIRE`); compa-ratio skipped / tranche excluded; payroll lines on `Hold` |
| **Pending** | Moonbound 90-Day Net Bookings | Warning (`POL-MS-PENDING`); included provisionally in forecast (`P3`); all lines on `Hold` |
| **Out of range** | Mythic Harbor 90-Day multiplier `1.75` | Info (`APP-CAP`); capped at `1.5` |
| **Market data quality** | Mexico City / Game Design / P4 (`P75 < P60`) | Warning (`STR-PCT-ORDER`); `P60` used as supplied; routed to `COMP` |
| **Policy** | `STF016` terminated `2027-06-15` | Warning (`POL-LEAVER`); prorated (`P2=DAILY`); 3 lines on `Hold` (`P1=HOLD`) |
| **Unknown value** | Unmapped city (`Seattle`), unknown level (`P9`), unknown team | Blocking; never guessed; lines held or blocked |

---

## Limitations

1. Synthetic dataset (`18` roster rows, `48` market rows, `37` equity rows) is small compared to enterprise populations; formula design scales cleanly via dynamic row ranges, while large populations (>10k rows) would benefit from database-backed staging.
2. Seeded-defect measurement (`n = 5`) evaluates single planted defects per run on deterministic checks; multi-defect interaction testing and repeated live LLM runs (`n >= 10`) are prioritized for Next Sprint.
3. Local Windows runs without LibreOffice cannot execute `RC-15` locally (`NOT RUN`); Excel/Sheets calculate formulas on open, and GitHub Actions CI runs headless LibreOffice recalculation on every commit.
