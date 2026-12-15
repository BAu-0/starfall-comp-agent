---
name: starfall-review
description: Run the Starfall compensation model, review its exceptions, validate the review and report to the user. Use when the user asks to run or rerun the Starfall review, process new data, or record a decision.
---

# Starfall review — procedure

Run commands from the repository root. Use `python` (or `python3` if `python` is not found).

## Step 0 — New-conversation session reviewer & environment check
1. At the start of a **new conversation**, reset any prior session reviewer and check the environment:
   `python skills/starfall-review/scripts/run_model.py --check --reset-operator`
2. If it reports missing packages, ask the user: "May I install pandas, openpyxl and pyyaml
   from requirements.txt?" Install only if they say yes: `pip install -r requirements.txt`.
3. Tell the user which folders will be used (the command prints them) and clearly note that
   original files in the data folder are **never modified**.
4. **Session reviewer registration (once per conversation):**
   - If the user has not yet provided their name in this conversation, pause once and show this
     exact disclaimer before running Step 1:
     > *"Illustrative demo disclaimer: For demonstration and audit-trail purposes only (in production, reviewer identity is enforced via corporate SSO/RBAC), please enter your name as the authorized reviewer for this session. Only this name will be allowed to record modifications during this conversation, and it resets automatically in any new conversation."*
   - Once the user provides their name (or if they already gave it in their opening message),
     pass `--operator "<user name>"` to `run_model.py` in Step 1 so it is locked for the session.

## Step 1 — Run the model
1. Run: `python skills/starfall-review/scripts/run_model.py --operator "<session reviewer>"`
   (On reruns within the same conversation, `--operator` may be omitted because the session
   reviewer is already registered in `memory/session_operator.json`.)
2. The last line printed is JSON: `{"status": ..., "run_id": ..., "run_folder": ...}`.
3. If status is `"STOP"`: open `<run_folder>/STOP.md`, tell the user exactly what is missing
   (file, sheet, column or rule) and how to fix it. Then stop. Do not continue.
4. If status is `"ERROR"`: show the error message and stop.

## Step 2 — Read the brief
Read `<run_folder>/agent_brief.json`. It contains: run summary, reconciliation result,
integrity result, folders used, the list of Blocking and Warning exceptions with evidence
and amounts, and the change versus the previous run. It contains no names.

## Step 3 — Investigate (optional, read-only)
For any exception you need to understand better, use:
`python skills/starfall-review/scripts/inspect.py <command> <argument>`
Commands: `employee <Employee ID or row key>`, `lines <Employee ID or row key>`,
`equity <Employee ID or Grant ID>`, `range <Market|Family|Level>`, `rule <label>`,
`exception <EX-id>`, `changes`.

## Step 4 — Write your notes
Write `<run_folder>/notes.json` following the schema in "Notes schema" below.
- One note for EVERY Blocking and Warning exception in the brief.
- Copy amounts exactly from the brief or `inspect.py` output, with their currency and the
  `amount_ref` given there. Do not round, convert or add amounts.
- `cite`: use the `source_file` and `source_rows`, and the `workbook_ref`, given in the brief.
- `owner`: one of the allowed owners. `question`: one concrete question for that owner.
- `recommendation`: a concrete next step. If a data correction seems needed, add a
  `proposed_change`; it will be decided by a person.
- `priority`: `P1` = blocks payroll or pay accuracy; `P2` = affects ranges or the cost forecast;
  `P3` = informational.
- `change_summary`: up to 5 bullets on what changed vs. the previous run, using the brief.
- `ceo_summary`: at most 150 words, only numbers that appear in the brief.

## Step 5 — Validate your notes (once)
Run: `python skills/starfall-review/scripts/check_notes.py --run <run_id>`
Do NOT edit `notes.json` after this step, even if notes are rejected.

## Step 6 — Build the report
Run: `python skills/starfall-review/scripts/render_report.py --run <run_id>`
It writes `<run_folder>/Agent_Review_Report.md` and updates `Starfall_Comp_Model.xlsx › Executive Summary › 6. Recommendations` from validated notes only.

## Step 7 — Report to the user (chat)
Use the "Chat message template" below. Cite files, rows, tabs and exception IDs exactly.
Remind the user that original source files are never modified, and ask what they decide on
the P1 items (no need to repeat their name — the registered session reviewer is already active).

## Step 8 — Record decisions (only if the user decides)
For each decision the user states, run:
`python skills/starfall-review/scripts/record_decision.py --key "<exception key>" --type <TYPE> [--field "<field>" --value "<value>"] --by "<name>" --quote "<user's exact words>"`
Types: `CORRECT_VALUE`, `EXCLUDE_FROM_PAYROLL`, `KEEP_ON_HOLD`, `ESCALATE`.
- Use the registered session reviewer name as `--by` automatically (so the user does not have
  to repeat their name on every change).
- If the user explicitly tries to record a decision under a **different** name than the
  registered session reviewer, pass that claimed name to `--by` so `record_decision.py`
  mechanically rejects it and explain the session-lock rule.
- If the tool rejects the decision, tell the user why.
- After recording, go back to Step 1 (a new run). Original files stay untouched (`RC-16` verified)
  and adjusted working copies are written to `<run_folder>/working_copies/`. In Step 7, include
  the "Decision impact" section from the report.

## Stop condition
Stop after Step 7 (or after the rerun in Step 8). Never continue to approve, release or
send anything.

## Error handling
- Any tool exits with an error → show the message, stop, suggest checking
  `docs/Runbook_and_Handover.md › Troubleshooting`.
- A path in `config/paths.yaml` does not exist → tell the user which one; do not edit the file.
- The user asks to change a policy, a rule or code → explain that this needs change control
  (`docs/Runbook_and_Handover.md › Changing a policy`) and is not done during a review.

## Notes schema
```json
{
  "run_id": "...",
  "agent_version": "1.0.0",
  "author_tool": "<your tool name>",
  "notes": [
    {
      "exception_id": "EX-001",
      "key": "...",
      "priority": "P1",
      "finding": "<= 40 words",
      "why_it_matters": "<= 40 words",
      "amounts": [
        {"amount": 0.00, "currency": "USD", "amount_ref": "<ref from brief>"}
      ],
      "cite": [
        {"file": "...", "rows": [8, 19]},
        {"workbook": "Exceptions", "id": "EX-001"}
      ],
      "owner": "HRIS",
      "question": "<= 30 words",
      "recommendation": "<= 30 words",
      "proposed_change": null
    }
  ],
  "change_summary": ["..."],
  "ceo_summary": "..."
}
```
`proposed_change`, when used:
```json
{"source": "roster", "row": 19, "field": "Employee ID", "current": "STF007", "proposed": "<value>", "reason": "<= 25 words"}
```

## Chat message template
**Starfall review complete — Run `<run_id>`**
Checks: `<ALL CHECKS PASS / CHECK FAILURES – DO NOT USE>` · Code: `<VERIFIED/MODIFIED>` · Notes: `<n>` accepted, `<m>` pending human review
**Totals:** forecast incentive cost USD `<x>` (`<y>`% of the global envelope). Payroll draft: `<a>` Ready, `<b>` Hold, `<c>` Rejected. Nothing has been released.
**Items that block payroll (P1):** for each: title — amount — owner — 📄 source file and rows — 📊 workbook tab and ID — ❓ question.
**What changed vs. the previous run:** bullets.
📁 **Your files:** `<run_folder>` → `Agent_Review_Report.md` · `Starfall_Comp_Model.xlsx` · `payroll_draft.csv` · `run_log.json` *(plus `working_copies/` when human corrections are applied; original files in `input/` are never modified)*
**Active session reviewer:** `<session reviewer>` *(illustrative demo control; resets on a new conversation)* — **What do you decide on the P1 items?**
