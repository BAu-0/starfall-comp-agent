"""Minimized, name-free agent brief builder (agent_brief.json)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any


def _q2_str(val: Any) -> str:
    if val is None or val == "":
        return "0.00"
    return f"{Decimal(str(val)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"


def build_agent_brief(
    *,
    engine_state: dict[str, Any],
    changes: dict[str, Any],
    controls: dict[str, Any],
) -> dict[str, Any]:
    """Build agent_brief.json with Blocking/Warning exceptions, amount_refs, changes, and ZERO names."""
    totals = engine_state["totals"]
    ps = engine_state["payroll_summary"]
    rec = engine_state["reconciliation"]
    amount_registry = engine_state["amount_registry"]

    envelopes_brief = [
        {
            "scope": e["scope"],
            "envelope": _q2_str(e["envelope_usd"]),
            "forecast": _q2_str(e["forecast_usd"]),
            "pct_used": f"{(Decimal(str(e['pct_used'])) * Decimal('100')):.1f}%",
            "status": e["status"],
        }
        for e in engine_state["envelopes"]
    ]

    brief_exceptions: list[dict[str, Any]] = []
    info_count = 0
    for ex in engine_state["exceptions"]:
        if ex["severity"] not in ("Blocking", "Warning"):
            info_count += 1
            continue
        amounts_list: list[dict[str, Any]] = []
        for ref_key, ref_obj in ex.get("evidence_amounts", {}).items():
            amounts_list.append(
                {
                    "amount": float(Decimal(str(ref_obj["amount"]))),
                    "currency": ref_obj["currency"],
                    "amount_ref": ref_key,
                    "label": ref_obj.get("label", ref_key),
                }
            )
        # Also expose payroll.hold_usd.<row_key> when available and not already listed
        rk = ex.get("row_key")
        hold_ref = f"payroll.hold_usd.{rk}" if rk else ""
        if hold_ref and hold_ref in amount_registry and not any(a["amount_ref"] == hold_ref for a in amounts_list):
            hr = amount_registry[hold_ref]
            amounts_list.append(
                {
                    "amount": float(Decimal(str(hr["amount"]))),
                    "currency": hr["currency"],
                    "amount_ref": hold_ref,
                    "label": f"Total payroll lines on Hold for {rk}",
                }
            )

        brief_exceptions.append(
            {
                "exception_id": ex["exception_id"],
                "key": ex["key"],
                "severity": ex["severity"],
                "family": ex["family"],
                "code": ex["code"],
                "category": ex["category"],
                "source_file": ex["source_file"],
                "source_sheet": ex["source_sheet"],
                "source_rows": ex["source_rows"],
                "record": ex["record"],
                "field": ex["field"],
                "detail": ex["detail"],
                "rule_ref": ex["rule_ref"],
                "treatment": ex["treatment"],
                "owner_suggested": ex["owner"],
                "blocks_payroll": ex["blocks_payroll"],
                "workbook_ref": ex["workbook_ref"],
                "amounts": amounts_list,
            }
        )

    return {
        "run_id": engine_state["run_id"],
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "folders": engine_state["folders"],
        "integrity": engine_state["integrity"],
        "reconciliation": {
            "banner": rec["banner"],
            "failed_checks": rec["failed_checks"],
            "not_run_checks": rec.get("not_run_checks", []),
        },
        "summary": {
            "headcount": totals["headcount"],
            "calculated": totals["calculated"],
            "provisional": totals["provisional"],
            "blocked": totals["blocked"],
            "forecast_incentive_usd": _q2_str(totals["forecast_incentive_usd"]),
            "target_tdc_usd": _q2_str(totals["target_tdc_usd"]),
            "annualized_equity_usd": _q2_str(totals["annualized_equity_usd"]),
            "envelopes": envelopes_brief,
            "payroll": {
                "ready": ps["ready"],
                "hold": ps["hold"],
                "rejected": ps["rejected"],
                "ready_usd": _q2_str(ps["ready_usd"]),
                "hold_usd": _q2_str(ps["hold_usd"]),
            },
        },
        "exceptions": brief_exceptions,
        "info_count": info_count,
        "changes": {
            "previous_run_id": changes.get("previous_run_id"),
            "inputs_changed": changes.get("inputs_changed", []),
            "rules_changed": changes.get("rules_changed", []),
            "totals_delta": changes.get("totals_delta", {}),
            "employees_added": changes.get("employees_added", []),
            "employees_removed": changes.get("employees_removed", []),
            "new_exceptions": changes.get("new_exceptions", []),
            "cleared_exceptions": changes.get("cleared_exceptions", []),
            "payroll_status_changes": changes.get("payroll_status_changes", []),
            "unchanged_summary": changes.get("unchanged_summary", []),
        },
        "decisions_applied": engine_state.get("decisions_applied", []),
        "allowed_owners": sorted(controls["owners"].keys()),
        "forbidden_phrases": list(controls["agent"]["forbidden_phrases"]),
    }
