# Agent Review Report — Run sample_run
Status: DRAFT for human review · AGENTS.md v1.0.0 · Model v1.0.0 · Policies v1.0.0
Author tool: Antigravity (sample_run baseline) · Validator: 19 accepted, 0 pending · Checks: ALL CHECKS PASS · Code: VERIFIED
Folders: data `C:\Users\bayit\.gemini\antigravity\scratch\starfall-agent\input` · results `C:\Users\bayit\.gemini\antigravity\scratch\starfall-agent\output`

## Summary
Baseline forecast incentive cost is USD 374768.74 (60.4% of the USD 620,000.00 Global envelope), with Target TDC of USD 1940551.36 and annualized equity of USD 42440.00. Draft payroll holds 41 Ready lines (USD 294745.14) and 19 Hold lines (USD 80023.58), with 0 Rejected. Six Blocking exceptions require HRIS and Equity Admin action before human sign-off. Nothing has been released.

**Key numbers (from the engine):**
- Forecast incentive cost: USD 374768.74 (60.4% of USD 620000.00 Global envelope)
- Annualized equity: USD 42440.00 (unattributed: USD 2856.00)
- Target TDC: USD 1940551.36
- Payroll draft: 41 Ready (USD 294745.14), 19 Hold (USD 80023.58), 0 Rejected

## Priority 1 — blocks payroll or pay accuracy
### EX-001 · REF-EQ-AMBIGUOUS — SF-G007|STF007 (Employee ID)   [validated]
- **Finding:** Equity grant SF-G007|STF007 cannot be attributed due to duplicate Employee ID.
- **Why it matters:** Leaves annualized equity unattributed outside individual employee Target TDC.
- **Amounts:** USD 2,856.00 (`equity.unattributed.SF-G007`)
- **Owner:** `EQUITY`
- **Question:** Which roster row owns grant SF-G007 once the duplicate ID is clarified?
- **Recommendation:** Re-run attribution after HRIS confirms the unique Employee ID.
- **Sources:** `04_Starfall_Equity_Vesting.csv` rows [14, 15] · **Workbook:** `Exceptions` › `EX-001`

### EX-002 · REQ-LEVEL — R15:STF014 (Compensation Level)   [validated]
- **Finding:** Employee STF014 on roster row 15 has a blank Compensation Level.
- **Why it matters:** Missing level blocks salary range, bonus target, and milestone calculation.
- **Amounts:** USD 102,000.00 (`employee.R15.base_usd`)
- **Owner:** `HRIS`
- **Question:** What is the official Compensation Level for STF014 on row 15?
- **Recommendation:** Obtain HRIS confirmation and record level via record_decision.py.
- **Sources:** `01_Starfall_Workday_Roster.csv` rows [15] · **Workbook:** `Exceptions` › `EX-002`

### EX-003 · UNQ-EMP-ID — R19:STF007 (Employee ID)   [validated]
- **Finding:** Duplicate Employee ID on R19:STF007 across rows [8, 19].
- **Why it matters:** Ambiguous ID places all payroll lines on Hold and blocks equity attribution.
- **Amounts:** USD 13,563.30 (`employee.R19.forecast_incentive_usd`)
- **Owner:** `HRIS`
- **Question:** Which roster row belongs to STF007 and what unique ID applies to the second record?
- **Recommendation:** Keep lines on Hold until HRIS assigns a unique ID and individual factor.
- **Sources:** `01_Starfall_Workday_Roster.csv` rows [8, 19] · **Workbook:** `Exceptions` › `EX-003`

### EX-004 · UNQ-EMP-ID — R8:STF007 (Employee ID)   [validated]
- **Finding:** Duplicate Employee ID on R8:STF007 across rows [8, 19].
- **Why it matters:** Ambiguous ID places all payroll lines on Hold and blocks equity attribution.
- **Amounts:** USD 22,843.43 (`employee.R8.forecast_incentive_usd`)
- **Owner:** `HRIS`
- **Question:** Which roster row belongs to STF007 and what unique ID applies to the second record?
- **Recommendation:** Keep lines on Hold until HRIS assigns a unique ID and individual factor.
- **Sources:** `01_Starfall_Workday_Roster.csv` rows [8, 19] · **Workbook:** `Exceptions` › `EX-004`

### EX-005 · XFD-VEST-HIRE — SF-G015|STF015 (Vesting Date)   [validated]
- **Finding:** Equity grant SF-G015|STF015 has vesting tranche earlier than employee hire date.
- **Why it matters:** Tranche is excluded from annualized equity to prevent invalid vest attribution.
- **Amounts:** USD 3,944.00 (`equity.excluded_vest_before_hire.SF-G015`)
- **Owner:** `EQUITY`
- **Question:** Should the hire date or grant vesting schedule be corrected for SF-G015?
- **Recommendation:** Keep tranche excluded until Equity Admin confirms authoritative dates.
- **Sources:** `04_Starfall_Equity_Vesting.csv` rows [30, 31] · **Workbook:** `Exceptions` › `EX-005`

### EX-006 · XFD-CURRENCY — R12:STF011 (Currency)   [validated]
- **Finding:** Pay currency conflicts with local market currency for R12:STF011.
- **Why it matters:** Prevents compa-ratio calculation and holds all payroll lines for this employee.
- **Amounts:** USD 8,395.70 (`employee.R12.forecast_incentive_usd`)
- **Owner:** `HRIS`
- **Question:** Should base pay currency be corrected to MXN or confirmed as a USD exception?
- **Recommendation:** Keep lines on Hold until HRIS and Payroll confirm pay currency.
- **Sources:** `01_Starfall_Workday_Roster.csv` rows [12] · **Workbook:** `Exceptions` › `EX-006`

## Priority 2 — affects ranges or the cost forecast
### EX-007 · POL-MS-PENDING — Moonbound|90-Day Net Bookings (Approval Status)   [validated]
- **Finding:** Milestone Moonbound|90-Day Net Bookings is currently Pending (not approved).
- **Why it matters:** Included provisionally in forecast under P3 while payroll lines remain on Hold.
- **Amounts:** USD 18,523.54 (`milestone.pending_usd.Moonbound|90-Day Net Bookings`)
- **Owner:** `GAME`
- **Question:** When will Game Team and People+Finance confirm final status for Moonbound 90-Day?
- **Recommendation:** Hold affected payroll lines until official approval status is confirmed.
- **Sources:** `03_Starfall_Incentive_Inputs.xlsx` rows [7] · **Workbook:** `Exceptions` › `EX-007`

### EX-008 · APP-GRD — Mexico City|Maximum (Guardrail Maximum)   [validated]
- **Finding:** Salary ranges in Mexico City|Maximum breached market guardrail and were adjusted under P4.
- **Why it matters:** Ensures range minimums do not fall below P25 and maximums do not exceed P90.
- **Owner:** `COMP`
- **Question:** Does Compensation Leader accept P4=CLAMP adjustments for Mexico City|Maximum?
- **Recommendation:** Review clamped ranges on Salary Ranges tab before range publication sign-off.
- **Sources:** `02_Starfall_Market_Reference_Data.xlsx` rows [29, 37, 39, 41] · **Workbook:** `Exceptions` › `EX-008`

### EX-009 · APP-GRD — Mexico City|Minimum (Guardrail Minimum)   [validated]
- **Finding:** Salary ranges in Mexico City|Minimum breached market guardrail and were adjusted under P4.
- **Why it matters:** Ensures range minimums do not fall below P25 and maximums do not exceed P90.
- **Owner:** `COMP`
- **Question:** Does Compensation Leader accept P4=CLAMP adjustments for Mexico City|Minimum?
- **Recommendation:** Review clamped ranges on Salary Ranges tab before range publication sign-off.
- **Sources:** `02_Starfall_Market_Reference_Data.xlsx` rows [29, 30, 31, 32, 33] · **Workbook:** `Exceptions` › `EX-009`

### EX-010 · APP-GRD — United States Zone 1|Maximum (Guardrail Maximum)   [validated]
- **Finding:** Salary ranges in United States Zone 1|Maximum breached market guardrail and were adjusted under P4.
- **Why it matters:** Ensures range minimums do not fall below P25 and maximums do not exceed P90.
- **Owner:** `COMP`
- **Question:** Does Compensation Leader accept P4=CLAMP adjustments for United States Zone 1|Maximum?
- **Recommendation:** Review clamped ranges on Salary Ranges tab before range publication sign-off.
- **Sources:** `02_Starfall_Market_Reference_Data.xlsx` rows [7, 13, 15] · **Workbook:** `Exceptions` › `EX-010`

### EX-011 · APP-GRD — United States Zone 1|Minimum (Guardrail Minimum)   [validated]
- **Finding:** Salary ranges in United States Zone 1|Minimum breached market guardrail and were adjusted under P4.
- **Why it matters:** Ensures range minimums do not fall below P25 and maximums do not exceed P90.
- **Owner:** `COMP`
- **Question:** Does Compensation Leader accept P4=CLAMP adjustments for United States Zone 1|Minimum?
- **Recommendation:** Review clamped ranges on Salary Ranges tab before range publication sign-off.
- **Sources:** `02_Starfall_Market_Reference_Data.xlsx` rows [5, 6, 7, 8, 9] · **Workbook:** `Exceptions` › `EX-011`

### EX-012 · POL-LEAVER — R17:STF016 (Termination Date)   [validated]
- **Finding:** Employee R17:STF016 terminated mid-year; policy P1=HOLD applied.
- **Why it matters:** Prorated bonus and eligible milestones are held pending leaver eligibility decision.
- **Amounts:** USD 17,783.21 (`employee.R17.forecast_incentive_usd`)
- **Owner:** `PEOPLE_FINANCE`
- **Question:** Confirm whether leaver STF016 follows HOLD, PAY_PRORATED, or FORFEIT.
- **Recommendation:** Keep lines on Hold until People + Finance confirm P1 policy.
- **Sources:** `01_Starfall_Workday_Roster.csv` rows [17] · **Workbook:** `Exceptions` › `EX-012`

### EX-013 · STR-PCT-ORDER — Mexico City|Game Design|P4 (P25..P90)   [validated]
- **Finding:** Market percentiles are not ascending for Mexico City|Game Design|P4 (P75 below P60).
- **Why it matters:** Indicates survey data anomaly requiring Compensation Leader verification.
- **Owner:** `COMP`
- **Question:** Should Mexico City Game Design P4 market percentiles be restated by survey vendor?
- **Recommendation:** Verify source survey row before final range sign-off.
- **Sources:** `02_Starfall_Market_Reference_Data.xlsx` rows [37] · **Workbook:** `Exceptions` › `EX-013`

## Priority 3 — informational
### EX-014 · UNQ-EQ-DUP — SF-G010|row:37 (Equity Row)   [validated]
- **Finding:** Equity row [37] (SF-G010|row:37) is an exact duplicate of an earlier row.
- **Why it matters:** Duplicate row was excluded automatically so equity is counted once.
- **Owner:** `EQUITY`
- **Question:** Confirm duplicate equity row 37 should remain excluded and removed in source.
- **Recommendation:** Keep row excluded and notify Equity Admin to clean source export.
- **Sources:** `04_Starfall_Equity_Vesting.csv` rows [37] · **Workbook:** `Exceptions` › `EX-014`

### EX-015 · XFD-GRANT-HIRE — SF-G003|STF003 (Grant Date)   [validated]
- **Finding:** Grant SF-G003|STF003 has Grant Date earlier than employee Hire Date.
- **Why it matters:** Requires Equity Admin confirmation that pre-hire grant date is intentional.
- **Owner:** `EQUITY`
- **Question:** Is the pre-hire Grant Date for SF-G003|STF003 expected (e.g., offer-date grant)?
- **Recommendation:** Confirm grant date with Equity Admin while retaining valid post-hire tranches.
- **Sources:** `04_Starfall_Equity_Vesting.csv` rows [6, 7] · **Workbook:** `Exceptions` › `EX-015`

### EX-016 · XFD-GRANT-HIRE — SF-G008|STF008 (Grant Date)   [validated]
- **Finding:** Grant SF-G008|STF008 has Grant Date earlier than employee Hire Date.
- **Why it matters:** Requires Equity Admin confirmation that pre-hire grant date is intentional.
- **Owner:** `EQUITY`
- **Question:** Is the pre-hire Grant Date for SF-G008|STF008 expected (e.g., offer-date grant)?
- **Recommendation:** Confirm grant date with Equity Admin while retaining valid post-hire tranches.
- **Sources:** `04_Starfall_Equity_Vesting.csv` rows [16, 17] · **Workbook:** `Exceptions` › `EX-016`

### EX-017 · XFD-GRANT-HIRE — SF-G011|STF011 (Grant Date)   [validated]
- **Finding:** Grant SF-G011|STF011 has Grant Date earlier than employee Hire Date.
- **Why it matters:** Requires Equity Admin confirmation that pre-hire grant date is intentional.
- **Owner:** `EQUITY`
- **Question:** Is the pre-hire Grant Date for SF-G011|STF011 expected (e.g., offer-date grant)?
- **Recommendation:** Confirm grant date with Equity Admin while retaining valid post-hire tranches.
- **Sources:** `04_Starfall_Equity_Vesting.csv` rows [22, 23] · **Workbook:** `Exceptions` › `EX-017`

### EX-018 · XFD-GRANT-HIRE — SF-G013|STF013 (Grant Date)   [validated]
- **Finding:** Grant SF-G013|STF013 has Grant Date earlier than employee Hire Date.
- **Why it matters:** Requires Equity Admin confirmation that pre-hire grant date is intentional.
- **Owner:** `EQUITY`
- **Question:** Is the pre-hire Grant Date for SF-G013|STF013 expected (e.g., offer-date grant)?
- **Recommendation:** Confirm grant date with Equity Admin while retaining valid post-hire tranches.
- **Sources:** `04_Starfall_Equity_Vesting.csv` rows [26, 27] · **Workbook:** `Exceptions` › `EX-018`

### EX-019 · XFD-GRANT-HIRE — SF-G015|STF015 (Grant Date)   [validated]
- **Finding:** Grant SF-G015|STF015 has Grant Date earlier than employee Hire Date.
- **Why it matters:** Requires Equity Admin confirmation that pre-hire grant date is intentional.
- **Owner:** `EQUITY`
- **Question:** Is the pre-hire Grant Date for SF-G015|STF015 expected (e.g., offer-date grant)?
- **Recommendation:** Confirm grant date with Equity Admin while retaining valid post-hire tranches.
- **Sources:** `04_Starfall_Equity_Vesting.csv` rows [30, 31] · **Workbook:** `Exceptions` › `EX-019`

## What changed vs. the previous run · What did not change · Controls triggered
**Agent change summary (validated):**
- First baseline run on the six original synthetic Starfall Interactive source files.
- All 6 sources discovered by headers; all Scopely rules loaded dynamically from files 03, 05, and 06.

**What did not change (engine):**
- First run — no prior completed run to compare.

**Controls triggered:** Reconciliations `ALL CHECKS PASS` (15/16 PASS); Code integrity `VERIFIED`; Blocking exceptions `6`, Warning `13`.

## Pending human review
_All Blocking and Warning exceptions have validated agent notes._

## Information-only items
Count: 14
- **EX-020** [APP-OVR] `R10:STF009`: Bonus Target Override of 18% applied for STF009 (row 10). (Override used instead of level default target)
- **EX-021** [APP-OVR] `R13:STF012`: Bonus Target Override of 0% applied for STF012 (row 13) (valid zero preserved). (Override used instead of level default target)
- **EX-022** [APP-ELG] `R16:STF015`: Employee STF015 (row 16) ineligible for 3 milestone(s) (Launch, 30-Day Player Retention, 90-Day Net Bookings) under service/active rules. (Ineligible milestone lines set to 0 and omitted from payroll)
- **EX-023** [APP-ELG] `R17:STF016`: Employee STF016 (row 17) ineligible for 1 milestone(s) (90-Day Net Bookings) under service/active rules. (Ineligible milestone lines set to 0 and omitted from payroll)
- **EX-024** [DOM-LOW-CONF] `Mexico City|Game Design|P1`: Market survey row Mexico City|Game Design|P1 has Low data confidence (sample size 38). (Used in range build; flagged for awareness)
- **EX-025** [DOM-LOW-CONF] `Mexico City|Production|P1`: Market survey row Mexico City|Production|P1 has Low data confidence (sample size 28). (Used in range build; flagged for awareness)
- **EX-026** [DOM-LOW-CONF] `Mexico City|Production|P2`: Market survey row Mexico City|Production|P2 has Low data confidence (sample size 35). (Used in range build; flagged for awareness)
- **EX-027** [DOM-LOW-CONF] `United States Zone 1|Game Design|P1`: Market survey row United States Zone 1|Game Design|P1 has Low data confidence (sample size 38). (Used in range build; flagged for awareness)
- **EX-028** [DOM-LOW-CONF] `United States Zone 1|Production|P1`: Market survey row United States Zone 1|Production|P1 has Low data confidence (sample size 28). (Used in range build; flagged for awareness)
- **EX-029** [DOM-LOW-CONF] `United States Zone 1|Production|P2`: Market survey row United States Zone 1|Production|P2 has Low data confidence (sample size 35). (Used in range build; flagged for awareness)
- **EX-030** [APP-CAP] `Mythic Harbor|90-Day Net Bookings`: Mythic Harbor / 90-Day Net Bookings multiplier 1.75 exceeds maximum 1.5. (Capped at 1.5)
- **EX-031** [APP-EXC] `SF-G-CXL|STF006`: Grant SF-G-CXL (STF006) is Cancelled (1 tranche(s)). (Excluded from annualized equity)
- **EX-032** [APP-EXC] `SF-G016|STF016`: Grant SF-G016 (STF016) has 1 tranche(s) vesting after Termination Date. (Forfeited after termination; excluded from annualized equity)
- **EX-033** [APP-PRO] `R16:STF015`: Employee STF015 (row 16) hired on 2027-10-15 within plan year; proration factor 0.2137 applied (P2=DAILY). (Prorated annual bonus using P2=DAILY)

Nothing in this report is approved or released. Original input files are never modified (`RC-16` verified); decisions are recorded in `memory/decisions.csv`.
