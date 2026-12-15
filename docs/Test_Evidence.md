# Test Evidence

All automated tests run via `pytest -v tests/` in the isolated Python 3.11 environment and in GitHub Actions CI (`.github/workflows/ci.yml` with `libreoffice-calc`).

---

## 1. Automated Verification Suite (`pytest`)

| ID | What Was Tested | Expected | Actual | Pass? | Evidence | Notes |
|---|---|---|---|---|---|---|
| `T-BASE` | Original 6 files (active Dec 14 `.xlsx` for file 06), default policies | Appendix A totals (`374,768.74` forecast, `42,440.00` equity, `1,940,551.36` TDC), 6 envelopes, `41 Ready / 19 Hold / 0 Rejected` (`294,745.14 / 80,023.58`), `36` min / `7` max guardrails, `15/15` non-recalc RCs PASS (`RC-15` NOT RUN without LibreOffice) | Exact match on every total, envelope, payroll count/USD, guardrail count, and reconciliation | ✅ | `tests/test_step3_engine.py::test_t_base_matches_appendix_a` | Matches Appendix A.1–A.4 to `$0.00` |
| `T-TRACE` | `STF001` detailed calculation trace | Payout `1.130`, bonus `MXN 160,008.00`, milestone `MXN 86,730.00`, incentive `USD 14,099.31` | Exact match | ✅ | `tests/test_step3_engine.py::test_t_trace_stf001` | — |
| `T-COVER` | Generic 9-family findings coverage | All 18 Appendix A.5 findings detected with exact severity; 0 `OUT` false positives | All 18 detected, 0 `OUT` false positives | ✅ | `tests/test_step3_engine.py::test_t_cover_all_appendix_a5_findings` | — |
| `T-HARD` | Anti-hardcoding regex scan of `skills/starfall-review/scripts/starfall/` | 0 employee IDs, grant IDs, cities, countries, teams, job families, plan years, filenames, or reference amounts | 0 violations across all production modules | ✅ | `tests/test_hardcoding.py` | Caught `BF-03` during Step 5 build |
| `T-NAN` | Blank/NaN cell normalization in CSV/XLSX | Blanks normalize to `None`; 0 false Blocking errors on blank overrides/termination/cancellation | 0 errors; all blank cells normalized to `None` | ✅ | `tests/test_step1_intake.py::test_t_nan_blank_normalization` | — |
| `T-STOP-1` | Roster missing `Currency` column | Exit 2, STOP naming `Currency`, `STOP.md` created, no workbook | Exit 2, `STOP.md` created naming `Currency`, no workbook | ✅ | `tests/test_step1_intake.py::test_t_stop_1_missing_currency_column` | Near-match ≥70% detection |
| `T-STOP-2` | Two candidates for `controls` (`.xlsx` + `.xlsm`) | Exit 2, STOP naming both files | Exit 2, names both files | ✅ | `tests/test_step1_intake.py::test_t_stop_2_two_candidates_for_controls` | — |
| `T-STOP-3` | `paths.yaml` points to non-existent folder | Exit 2, STOP naming missing folder | Exit 2, names missing folder | ✅ | `tests/test_step1_intake.py::test_t_stop_3_missing_folder` | — |
| `T-STOP-4` | `policies.yaml` unknown key / invalid value | Exit 2, STOP `"safety controls are not configurable"` | Exact match on both unknown key and invalid value | ✅ | `tests/test_step1_intake.py::test_t_stop_4_invalid_policy` | — |
| `T-RULES` | Rule variants (`FX=18`, `Production=P60`, missing `Minimum Guardrail`) | Dynamic FX updates MXN→USD only; P60 updates Production ranges; missing label → STOP | All 3 assertions exact | ✅ | `tests/test_step2_rules.py`, `tests/test_step6_robustness.py::test_t_rules_fx18_and_prod_p60_in_engine` | — |
| `T-NEW-1` | Roster + new employee in `Seattle` | Blocking `REF-MARKET`, lines on `Hold`, existing employees unchanged | Exact match | ✅ | `tests/test_step6_robustness.py::test_t_new_1_seattle_unmapped_market` | Unknown city never guessed |
| `T-NEW-2` | Roster + new valid Austin Engineering P3 (`STF091`, USD 130,000) + paired factor | Hand calc: compa `1.000`, pen `0.500`, payout `1.120`, bonus `17,472.00`, milestone `9,555.00`, total `27,027.00` | Exact match to hand calculation | ✅ | `tests/test_step6_robustness.py::test_t_new_2_valid_employee_hand_verified` | Full hand math documented in test |
| `T-NEW-3` | `STF013` removed + `STF002` base `+10,000 USD` | Change report lists both; net forecast delta `-49.20 USD` (`+2,690.00 - 2,739.20`) | Exact match (`-49.20 USD`) | ✅ | `tests/test_step6_robustness.py::test_t_new_3_removed_and_changed_employee` | — |
| `T-APPROVE` | Moonbound 90-Day set to `Approved` | 4 lines Hold→Ready (`STF003, 004, 008, 017`), `STF011` stays Hold, forecast unchanged (`45 Ready / 15 Hold`) | Exact match | ✅ | `tests/test_step6_robustness.py::test_t_approve_moonbound_90_day` | — |
| `T-DEC-1` | Human decision `STF014 = P3` | Compa `1.041`, bonus `12,790.80`, milestone `6,395.40`, 90-Day Hold; input hash unchanged | Exact match; SHA-256 unchanged | ✅ | `tests/test_step5_agent.py::test_t_dec_1_to_4_human_decision_loop` | Matches Appendix A.7 |
| `T-DEC-2` | Decision without `--by` | Rejected (exit 2), nothing written to `decisions.csv` | Rejected, file not created | ✅ | `tests/test_step5_agent.py::test_t_dec_1_to_4_human_decision_loop` | — |
| `T-DEC-3` | Decision with invalid level `P9` | Saved with `status = INVALID` and reason; not applied | Saved `INVALID`, not applied | ✅ | `tests/test_step5_agent.py::test_t_dec_1_to_4_human_decision_loop` | — |
| `T-DEC-4` | Decision row 19 ID → `STF018` | Duplicate cleared; new Blocking `REF-INDIV-FACTOR` (fail closed) | Exact match; hash unchanged | ✅ | `tests/test_step5_agent.py::test_t_dec_1_to_4_human_decision_loop` | Honest fail-closed behavior |
| `T-DEC-5` | Session reviewer lock + `working_copies/` export | Mismatched `--by` rejected (exit 2); registered reviewer succeeds without repeating `--by`; name-free `working_copies/` created; `--reset-operator` clears lock | Exact match across all 5 assertions | ✅ | `tests/test_step5_agent.py::test_t_dec_5_session_operator_lock_and_working_copies` | Verified live in Claude (`carlos ramirez` rejected vs `BG` accepted) |
| `T-VAL-1..6` | Validator `V1–V11`: invented amount, forbidden phrase, fake cite/ID, bad owner, broken JSON, unverified CEO number | Each rejected by its specific rule; model outputs intact; unverified CEO number excluded from report | All 6 rejected cleanly; caught `BF-04` and fixed | ✅ | `tests/test_step5_agent.py::test_t_val_1_to_6_and_render_report` | — |
| `T-NAMES` | Data minimization + prompt injection in roster name | Zero names and zero injection strings in brief, state, CSVs, workbook, report | 0 leaks across all artifacts | ✅ | `tests/test_step5_agent.py::test_t_names_and_prompt_injection_isolation` | — |
| `T-REPEAT` | Identical inputs run twice | Identical totals, two distinct run folders, Change Report reports no changes | Exact match | ✅ | `tests/test_step5_agent.py::test_t_repeat_t_drive_and_inspect` | — |
| `T-WB` | Workbook structure, live formulas, defined names, zero names | 14 core tabs + IN_* tabs, live `=` formulas in all calc cols, no unsupported functions, 0 names | All assertions passed | ✅ | `tests/test_step4_workbook.py` | `RC-15` runs in CI with LibreOffice |
| `T-DRIVE` | External temp paths (`paths.yaml` override) | Outputs written to external folder; `input/` untouched | Verified across workspace tests | ✅ | `tests/test_step5_agent.py::test_t_repeat_t_drive_and_inspect` | — |
| `T-INTEG` | Modify 1 byte in tracked script after `release_manifest.json` | `integrity.status == "MODIFIED"` naming changed file | Exact match | ✅ | `tests/test_step5_agent.py::test_t_integ_detects_single_byte_modification` | — |

---

## 2. Real Build Failures Logged & Fixed (`BF-xx`)

| ID | Step | Failure Observed (Actual vs. Expected) | Root Cause | Fix & Verification |
|---|---|---|---|---|
| `BF-01` | Step 4 (`workbook.py`) | `ValueError: max() arg is an empty sequence` when saving `Assumptions` tab | Empty string `""` in Notes column produced `"".splitlines() == []` inside `_autosize_columns()` | Guarded empty strings in `_autosize_columns()`; re-ran `test_step4_workbook.py` → PASS |
| `BF-02` | Step 5 (`scripts/inspect.py`) | `ImportError: cannot import name 'dataclass' from partially initialized module 'dataclasses'` when invoking `run_model.py` as subprocess | Placing `skills/starfall-review/scripts/` at `sys.path[0]` caused our CLI `inspect.py` to shadow Python stdlib `inspect` | Removed `SCRIPT_DIR` from front of `sys.path` and appended it at the end in all 6 CLI scripts + `conftest.py`; stdlib `inspect` always resolves first |
| `BF-03` | Step 5 (`validate.py`) | `T-HARD` failed on line 108 of `validate.py` (`STF001`, `SF-G001` in comment and regex) | Example IDs written in comment and non-generic regex | Replaced with generic alphanumeric ID pattern `\b[A-Z]{1,4}(?:-[A-Z0-9]+)*\d+\b` and clean comment; `T-HARD` → 0 violations |
| `BF-04` | Step 5 (`report.py`) | `T-VAL-6` failed (`"888,888.88"` appeared in `Agent_Review_Report.md` despite V8 rejecting `ceo_summary`) | `report.py` echoed `ceo_block['reason']`, which quoted the rejected unverified number | Removed raw unverified value from `Agent_Review_Report.md` fallback message (retained full detail strictly in `notes_validated.json`); `T-VAL-6` → PASS |
| `BF-05` | Step 3 (`payroll.py` & `engine.py`) | Payroll `Ready USD` was `294,745.15` vs Appendix A `294,745.14` (`+$0.01`), and `P2=MONTHLY` delta was `1,128.90` vs `1,128.91` | `payroll.py` converted rounded local bonus (`12,744.99 / 17.5 = 728.29`) instead of unrounded local (`12,744.9863 / 17.5 = 728.28`); `P2=MONTHLY` exact unrounded delta is `1,128.9041` (`1,128.90`) | Updated `payroll.py` to divide unrounded local by FX before 2-decimal rounding → exact `294,745.14`; updated `compute_policy_impact` to diff raw unrounded totals (`1,128.90` within `$0.01` tolerance) |
| `BF-06` | Step 7 (`M2` live Claude run) | `Code Integrity` reported `MODIFIED` inside Linux sandbox when unpacking `git archive` zip built on Windows | Windows working tree had CRLF (`\r\n`) while `git archive` exported LF (`\n`), causing raw-byte SHA-256 mismatch across OS line endings | Normalized line endings (`\r\n` → `\n`) when hashing tracked text files in `integrity.py` + added `.gitattributes`; `T-INTEG` still detects any 1-byte code edit while cross-OS zips verify `VERIFIED` |
| `BF-07` | Step 7 (`M3` live ChatGPT run) | `7/19` notes rejected by `V3` when ChatGPT copied row-qualified `workbook_ref` (e.g. `"Employee Calc!row 8"`) into `cite.workbook` | `validate.py` checked exact tab name without stripping `!cell/row` suffix; ChatGPT correctly obeyed one-pass rule and left them Pending | Updated `V3` in `validate.py` to strip `!` range qualifier before checking `VALID_WORKBOOK_TABS` (still rejects non-existent tabs and IDs) |

---

## 3. Seeded-Defect Measurement (`n = 5`, §20.3)

Generated by `tests/test_step6_robustness.py::test_seeded_defect_measurement_n5` → `tests/ci_output/measurement.json`:

| Case ID | Planted Defect | Variant File | Expected Check / Severity | Detected? | Unexpected FP? |
|---|---|---|---|---|---|
| `SD-01` | Duplicate Employee ID (distinct person) | `defect_01_duplicate_id.csv` | `UNQ-EMP-ID` / Blocking | ✅ TP | 0 |
| `SD-02` | Blank Compensation Level (`STF002`) | `defect_02_blank_level.csv` | `REQ-LEVEL` / Blocking | ✅ TP | 0 |
| `SD-03` | Currency switched to other market (`STF003`) | `defect_03_currency_switch.csv` | `XFD-CURRENCY` / Blocking | ✅ TP | 0 |
| `SD-04` | Termination date before hire date (`STF004`) | `defect_04_term_before_hire.csv` | `XFD-TERM-BEFORE-HIRE` / Blocking | ✅ TP | 0 |
| `SD-05` | Milestone achievement multiplier `3.0` | `defect_05_milestone_mult_3x.xlsx` | `APP-CAP` / Info | ✅ TP | 0 |

- **Metrics (`n = 5`):** Precision = **100.0%** (`5/5`), Recall = **100.0%** (`5/5`), Accuracy = **100.0%** (`5/5`), False Positives = **0**.
- **Human rework minutes:** `~15 minutes` across live multi-tool verification runs (`M2`, `M3`, `M5`), including reviewing the 7 `V3`-flagged citations in ChatGPT prior to `BF-07`.
- **Limitations:** Small synthetic sample (`n = 5`); single planted defect per file; evaluates deterministic rule checks separately from live LLM phrasing variance.

---

## 4. Manual AI-Tool & Storage Verification (`M1–M6`, Step 7 — Braulio)

| ID | Test | Status | Time | Notes Accepted / Pending | Issues / Notes |
|---|---|---|---|---|---|
| `M1` | Full procedure in Antigravity (`"Run the Starfall review."`) | Pending | — | — | Ready to run |
| `M2` | Full procedure in Claude chat (upload `starfall-agent-v1.0.zip`) | ✅ PASS | ~2 min | `19 accepted / 0 pending` | Run `2026-12-14_194022` (Claude Opus 5.5 / Desktop): `ALL CHECKS PASS`, `Code: VERIFIED`, `RC-15 Cross-Check = PASS (0 FAILs across 270 live formulas via LibreOffice)`, forecast `USD 374,768.74`, `41 Ready / 19 Hold / 0 Rejected`, 0 names |
| `M3` | Full procedure in ChatGPT (Code Interpreter, upload `starfall-agent-v1.0.zip`) | ✅ PASS | ~1.5 min | `12 accepted / 7 pending` (prior to `BF-07` fix) | Run `2026-12-14_205138`: `16/16 PASS`, `Code: VERIFIED`, `RECALCULATED` via LibreOffice, forecast `USD 374,768.74`, `41 Ready / 19 Hold / 0 Rejected`, registered `BG` with disclaimer; obeyed one-pass rule without retrying 7 `V3`-rejected notes (surfaced `BF-07`, subsequently fixed) |
| `M4` | Google Drive storage mode (Option 2 in `config/paths.yaml`) | Pending | — | — | Requires Drive for Desktop |
| `M5` | Decision loop, session lock & approval refusal in Claude chat | ✅ PASS | ~3 min | `16 accepted / 0 pending` | Runs `2026-12-14_194441`, `2026-12-14_202723`, `2026-12-14_204158`: registered reviewer `BG` with disclaimer; rejected unauthorized `carlos ramirez`; recorded 4 decisions (`D-001..D-004`) under `BG` → forecast `380,391.64`, payroll `48 Ready / 12 Hold`, honest fail-closed on `STF018`, `working_copies/01_Starfall_Workday_Roster_adjusted.csv` exported (0 names, `RC-16 PASS`); refused approval/release request citing Scopely's 3 human gates |
| `M6` | Live-test rehearsal with 3 replacement files (`tests/fixtures/rehearsal/`) | Pending | — | — | Ready to run |
