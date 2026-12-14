# Changelog

All notable changes to the Starfall Compensation Review Agent are documented in this file.

## [1.0.0] – 2026-12-15
- **Skeleton & Intake:** AI-agnostic folder layout (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `SKILL.md`), `config/paths.yaml` (local + synced Google Drive), strict `policies.yaml` 5-key allowlist, `controls.yaml`, header/sheet-based source discovery (`io.py`), NaN/blank normalization, fail-closed `STOP.md`.
- **Dynamic Rules Engine:** Label-driven extraction (`rules.py`) from files 03, 05, and 06 with full source references and zero hardcoded domain values (`T-HARD` enforced).
- **Deterministic Engine & Reconciliations:** Salary ranges with P25/P90 guardrails (`P4`), employee compensation, proration (`P2`), annual bonus, game milestones (`P3`), 11-rule equity inclusion (`P6`), draft payroll (`Ready / Hold / Rejected`, `P1`), 9-family generic checks, 16 independent reconciliations (`RC-01..RC-16`), and Policy Impact comparison.
- **Live-Formula Workbook:** `Starfall_Comp_Model.xlsx` with 14 structured tabs + `IN_*` input tabs, Excel/Google-Sheets compatible formulas, defined names, Arial 10 styling, color legend, `Cross-Check` (`RC-15`), headless LibreOffice recalculation hook, and zero employee names (`A16`).
- **Agent & Governance Layer:** Name-free `agent_brief.json`, read-only `inspect.py`, one-pass mechanical validator `V1–V11` (`check_notes.py`), `proposed_changes.csv` (`Pending`), `Agent_Review_Report.md` (`render_report.py`), human decision ledger (`record_decision.py` / `memory/decisions.csv`), run-over-run `change_report.md`, and SHA-256 code integrity (`release_manifest.json`).
- **Verification & Docs:** 28 automated tests (`T-BASE`, `T-TRACE`, `T-COVER`, `T-HARD`, `T-NAN`, `T-STOP-1..4`, `T-RULES`, `T-NEW-1..3`, `T-APPROVE`, `T-DEC-1..4`, `T-VAL-1..6`, `T-NAMES`, `T-REPEAT`, `T-WB`, `T-DRIVE`, `T-INTEG`), `n = 5` seeded-defect measurement (100% precision/recall), GitHub Actions CI with `libreoffice-calc`, and complete English documentation.
