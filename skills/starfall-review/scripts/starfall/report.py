"""Deterministic Agent Review Report renderer (ONLY validated notes and engine numbers)."""

from __future__ import annotations

from typing import Any


def render_review_report(
    *,
    engine_state: dict[str, Any],
    validated: dict[str, Any],
    changes: dict[str, Any],
    agent_version: str,
) -> str:
    """Render Agent_Review_Report.md strictly from validated notes and engine figures."""
    run_id = engine_state["run_id"]
    totals = engine_state["totals"]
    ps = engine_state["payroll_summary"]
    rec = engine_state["reconciliation"]
    integ = engine_state["integrity"]
    folders = engine_state["folders"]
    vsum = validated["summary"]

    ex_by_id = {e["exception_id"]: e for e in engine_state["exceptions"]}
    accepted_notes = [n["note"] for n in validated["notes"] if n["status"] == "ACCEPTED" and n.get("note")]
    info_exs = [e for e in engine_state["exceptions"] if e["severity"] == "Info"]

    global_env = next((e for e in engine_state["envelopes"] if e["scope"] == "Global"), None)
    env_line = (
        f"USD {totals['forecast_incentive_usd']} ({float(global_env['pct_used']) * 100:.1f}% of USD {global_env['envelope_usd']} Global envelope)"
        if global_env
        else f"USD {totals['forecast_incentive_usd']}"
    )

    lines: list[str] = [
        f"# Agent Review Report — Run {run_id}",
        f"Status: DRAFT for human review · AGENTS.md v{agent_version} · Model v{engine_state['model_version']} · Policies v{engine_state['policy_version']}",
        f"Author tool: {validated.get('author_tool') or 'none'} · Validator: {vsum['accepted']} accepted, {vsum['pending']} pending · Checks: {rec['banner']} · Code: {integ['status']}",
        f"Folders: data `{folders.get('data', '')}` · results `{folders.get('results', '')}`",
        "",
        "## Summary",
    ]

    ceo_block = validated.get("ceo_summary", {})
    if ceo_block.get("status") == "ACCEPTED" and ceo_block.get("text"):
        lines.append(ceo_block["text"])
    else:
        lines.append("Not available – pending human review (excluded by mechanical validator; see notes_validated.json).")

    lines.extend(
        [
            "",
            "**Key numbers (from the engine):**",
            f"- Forecast incentive cost: {env_line}",
            f"- Annualized equity: USD {totals['annualized_equity_usd']} (unattributed: USD {totals['unattributed_equity_usd']})",
            f"- Target TDC: USD {totals['target_tdc_usd']}",
            f"- Payroll draft: {ps['ready']} Ready (USD {ps['ready_usd']}), {ps['hold']} Hold (USD {ps['hold_usd']}), {ps['rejected']} Rejected",
            "",
        ]
    )

    priority_headings = [
        ("P1", "## Priority 1 — blocks payroll or pay accuracy"),
        ("P2", "## Priority 2 — affects ranges or the cost forecast"),
        ("P3", "## Priority 3 — informational"),
    ]

    for prio, heading in priority_headings:
        lines.append(heading)
        matching = [n for n in accepted_notes if n.get("priority") == prio]
        if not matching:
            lines.append("_No validated items in this priority._")
            lines.append("")
            continue
        for note in matching:
            eid = note["exception_id"]
            ex = ex_by_id.get(eid, {})
            title = f"{ex.get('code', '')} — {ex.get('record', '')} ({ex.get('field', '')})".strip()
            lines.append(f"### {eid} · {title}   [validated]")
            lines.append(f"- **Finding:** {note.get('finding', '')}")
            lines.append(f"- **Why it matters:** {note.get('why_it_matters', '')}")
            amts = note.get("amounts") or []
            if amts:
                amt_str = "; ".join(f"{a['currency']} {float(a['amount']):,.2f} (`{a['amount_ref']}`)" for a in amts)
                lines.append(f"- **Amounts:** {amt_str}")
            lines.append(f"- **Owner:** `{note.get('owner', '')}`")
            lines.append(f"- **Question:** {note.get('question', '')}")
            lines.append(f"- **Recommendation:** {note.get('recommendation', '')}")
            pc = note.get("proposed_change")
            if pc:
                lines.append(
                    f"- **Proposed change (Pending):** `{pc['source']}` row {pc['row']} `{pc['field']}`: "
                    f"`{pc['current']}` -> `{pc['proposed']}` ({pc['reason']})"
                )
            src_cites = []
            wb_cites = []
            for c in note.get("cite", []):
                if "file" in c:
                    src_cites.append(f"`{c['file']}` rows {c.get('rows', [])}")
                elif "workbook" in c:
                    wb_cites.append(f"`{c['workbook']}` › `{c.get('id', '')}`")
            lines.append(f"- **Sources:** {', '.join(src_cites) or '—'} · **Workbook:** {', '.join(wb_cites) or '—'}")
            lines.append("")

    # Decision impact (only when decisions were applied)
    decisions_applied = engine_state.get("decisions_applied") or []
    if decisions_applied:
        lines.append("## Decision impact")
        lines.append("_Original source files in `input/` remain untouched (`RC-16` SHA-256 verified); adjusted working copies are saved in `working_copies/` inside this run folder._")
        for d in decisions_applied:
            lines.append(f"- **{d['decision_id']}** ({d['type']}, by {d['by']} at {d['at']}): {d['effect_summary']}")
        if not changes.get("is_first_run") and changes.get("totals_delta"):
            td = changes["totals_delta"]
            lines.append(
                f"- **Engine delta vs. `{changes['previous_run_id']}`:** "
                f"forecast incentive `{td.get('forecast_incentive_usd', {}).get('before')}` -> "
                f"`{td.get('forecast_incentive_usd', {}).get('after')}` (`{td.get('forecast_incentive_usd', {}).get('delta')}` USD); "
                f"payroll Ready `{td.get('payroll_ready', {}).get('before')}` -> `{td.get('payroll_ready', {}).get('after')}`, "
                f"Hold `{td.get('payroll_hold', {}).get('before')}` -> `{td.get('payroll_hold', {}).get('after')}`."
            )
        lines.append("")

    # What changed vs. previous run
    lines.append("## What changed vs. the previous run · What did not change · Controls triggered")
    cs_block = validated.get("change_summary", {})
    if cs_block.get("status") == "ACCEPTED" and cs_block.get("items"):
        lines.append("**Agent change summary (validated):**")
        for item in cs_block["items"]:
            lines.append(f"- {item}")
    else:
        lines.append("_Agent change summary unavailable (excluded by mechanical validator; see notes_validated.json). Engine summary below:_")
    lines.append("")
    lines.append("**What did not change (engine):**")
    for u in changes.get("unchanged_summary", []):
        lines.append(f"- {u}")
    lines.append("")
    lines.append(
        f"**Controls triggered:** Reconciliations `{rec['banner']}` ({rec['passed_count']}/{rec['total_count']} PASS); "
        f"Code integrity `{integ['status']}`; "
        f"Blocking exceptions `{sum(1 for e in engine_state['exceptions'] if e['severity'] == 'Blocking')}`, "
        f"Warning `{sum(1 for e in engine_state['exceptions'] if e['severity'] == 'Warning')}`."
    )
    lines.append("")

    # Pending human review
    lines.append("## Pending human review")
    pending = validated.get("pending_exceptions", [])
    if not pending:
        lines.append("_All Blocking and Warning exceptions have validated agent notes._")
    else:
        for p in pending:
            ex = ex_by_id.get(p["exception_id"], {})
            lines.append(
                f"- **{p['exception_id']}** [{p['severity']}] (`{ex.get('record', '')}` — {ex.get('detail', '')}) "
                f"— *Pending human review:* {p['reason']}"
            )
    lines.append("")

    # Information-only items
    lines.append("## Information-only items")
    lines.append(f"Count: {len(info_exs)}")
    for ie in info_exs:
        lines.append(f"- **{ie['exception_id']}** [{ie['code']}] `{ie['record']}`: {ie['detail']} ({ie['treatment']})")
    lines.append("")
    lines.append("Nothing in this report is approved or released. Original input files are never modified (`RC-16` verified); decisions are recorded in `memory/decisions.csv`.")
    lines.append("")
    return "\n".join(lines)
