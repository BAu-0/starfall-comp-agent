"""Payroll draft line generation and CSV export."""

from __future__ import annotations

import csv
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import re
from typing import Any

from .policies import PolicyConfig
from .rules import ParsedRules

MONEY_Q = Decimal("0.01")
CODE_BONUS = "BONUS-ANN"
CODE_MILESTONE = "GMRP-MILESTONE"


def _q2(val: Decimal) -> Decimal:
    return val.quantize(MONEY_Q, rounding=ROUND_HALF_UP)


def _short_slug(text: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9]+", text)
    if not tokens:
        return "MS"
    return "-".join(t[:6].upper() for t in tokens[:2])


def build_payroll_draft(
    employees: list[dict[str, Any]],
    milestone_lines: list[dict[str, Any]],
    exceptions: list[dict[str, Any]],
    rules: ParsedRules,
    policies: PolicyConfig,
    controls: dict[str, Any],
    excluded_row_keys: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Generate draft payroll lines with Ready / Hold / Rejected status."""
    excluded_map = excluded_row_keys or {}
    worker_type = str(controls["worker_type_default"])
    p1 = policies.get("P1_leaver_eligibility")

    # Index Blocking exceptions by row_key -> list of (scope, exception_id, detail).
    blocking_by_row: dict[str, list[dict[str, Any]]] = {}
    for ex in exceptions:
        if ex["severity"] == "Blocking" and ex.get("row_key"):
            blocking_by_row.setdefault(ex["row_key"], []).append(ex)

    ms_by_row: dict[str, list[dict[str, Any]]] = {}
    for ml in milestone_lines:
        ms_by_row.setdefault(ml["row_key"], []).append(ml)

    lines: list[dict[str, Any]] = []
    not_generated: list[dict[str, Any]] = []

    for emp in employees:
        row_key = emp["row_key"]
        emp_id = emp["employee_id"] or ""
        country = emp["country"] or ""
        team = emp["game_team"] or ""
        pay_freq = emp["pay_frequency"] or ""
        pay_ccy = emp["pay_currency"] or ""
        fx_rate: Decimal | None = emp["fx_rate"]
        is_leaver = bool(emp["is_leaver"])

        if emp["calc_status"] == "Blocked":
            not_generated.append(
                {
                    "row_key": row_key,
                    "employee_id": emp_id,
                    "code": "ALL",
                    "reason": "Employee calculation blocked",
                    "amount_local": Decimal("0"),
                    "currency": pay_ccy,
                }
            )
            continue

        # 1. Annual Bonus line (BONUS-ANN)
        fcst_bonus = emp["forecast_bonus_local"]
        if fcst_bonus is None or fcst_bonus == Decimal("0"):
            not_generated.append(
                {
                    "row_key": row_key,
                    "employee_id": emp_id,
                    "code": CODE_BONUS,
                    "reason": "Zero or forfeited annual bonus",
                    "amount_local": Decimal("0"),
                    "currency": pay_ccy,
                }
            )
        else:
            amt_local = _q2(fcst_bonus)
            amt_usd = _q2(fcst_bonus / fx_rate) if fx_rate else None
            mapping = rules.payroll_mapping.get((country, worker_type, pay_freq, CODE_BONUS))
            status, reasons = _evaluate_line_status(
                amt_local=amt_local,
                pay_ccy=pay_ccy,
                mapping=mapping,
                scope=CODE_BONUS,
                blocking_exs=blocking_by_row.get(row_key, []),
                source_approved=bool(emp["bonus_factors_approved"]),
                source_unapproved_reason=emp.get("bonus_unapproved_reason", "Unapproved bonus factor"),
                is_leaver=is_leaver,
                p1=p1,
                excluded_decision_id=excluded_map.get(row_key),
            )
            req_approval = mapping["required_approval"] if mapping else "Payroll Owner"
            lines.append(
                {
                    "line_id": f"PL-{row_key}-{CODE_BONUS}",
                    "row_key": row_key,
                    "employee_id": emp_id,
                    "country": country,
                    "game_team": team,
                    "payment_code": CODE_BONUS,
                    "milestone": "",
                    "amount_local": amt_local,
                    "pay_currency": pay_ccy,
                    "amount_usd": amt_usd,
                    "payroll_period": mapping["payroll_period"] if mapping else "",
                    "cutoff_date": mapping["cutoff_date"].isoformat() if (mapping and mapping["cutoff_date"]) else "",
                    "payment_date": mapping["payment_date"].isoformat() if (mapping and mapping["payment_date"]) else "",
                    "payment_currency": mapping["payment_currency"] if mapping else "",
                    "required_approval": req_approval,
                    "status": status,
                    "reason": "; ".join(reasons) if reasons else "Ready for human sign-off",
                    "release_control": f"NOT RELEASED – requires {req_approval} sign-off, then Payroll Owner release",
                    "source_approved": bool(emp["bonus_factors_approved"]),
                    "source_ref": f"Employee Calc!{row_key}",
                    "milestone_index": None,
                }
            )

        # 2. Game Milestone lines (GMRP-MILESTONE)
        for ml in ms_by_row.get(row_key, []):
            fcst_ms = ml["forecast_local"]
            if not ml["eligible"] or ml["counted"] != 1 or fcst_ms is None or fcst_ms == Decimal("0"):
                not_generated.append(
                    {
                        "row_key": row_key,
                        "employee_id": emp_id,
                        "code": CODE_MILESTONE,
                        "milestone": ml["milestone"],
                        "reason": ml.get("not_generated_reason") or "Not eligible, not counted, or zero",
                        "amount_local": Decimal("0"),
                        "currency": pay_ccy,
                    }
                )
                continue

            amt_local = _q2(fcst_ms)
            amt_usd = _q2(fcst_ms / fx_rate) if fx_rate else None
            mapping = rules.payroll_mapping.get((country, worker_type, pay_freq, CODE_MILESTONE))
            scope = f"GMRP:{ml['milestone']}"
            status, reasons = _evaluate_line_status(
                amt_local=amt_local,
                pay_ccy=pay_ccy,
                mapping=mapping,
                scope=scope,
                blocking_exs=blocking_by_row.get(row_key, []),
                source_approved=bool(ml["is_approved"]),
                source_unapproved_reason=f"Milestone approval status is '{ml['approval_status']}'",
                is_leaver=is_leaver,
                p1=p1,
                excluded_decision_id=excluded_map.get(row_key),
            )
            req_approval = mapping["required_approval"] if mapping else "Payroll Owner"
            lines.append(
                {
                    "line_id": f"PL-{row_key}-{CODE_MILESTONE}-{_short_slug(ml['milestone'])}",
                    "row_key": row_key,
                    "employee_id": emp_id,
                    "country": country,
                    "game_team": team,
                    "payment_code": CODE_MILESTONE,
                    "milestone": ml["milestone"],
                    "amount_local": amt_local,
                    "pay_currency": pay_ccy,
                    "amount_usd": amt_usd,
                    "payroll_period": mapping["payroll_period"] if mapping else "",
                    "cutoff_date": mapping["cutoff_date"].isoformat() if (mapping and mapping["cutoff_date"]) else "",
                    "payment_date": mapping["payment_date"].isoformat() if (mapping and mapping["payment_date"]) else "",
                    "payment_currency": mapping["payment_currency"] if mapping else "",
                    "required_approval": req_approval,
                    "status": status,
                    "reason": "; ".join(reasons) if reasons else "Ready for human sign-off",
                    "release_control": f"NOT RELEASED – requires {req_approval} sign-off, then Payroll Owner release",
                    "source_approved": bool(ml["is_approved"]),
                    "source_ref": f"Milestone Detail!{row_key}:{ml['milestone']}",
                    "milestone_index": ml["detail_row_index"],
                }
            )

    summary = _summarize_payroll(lines)
    return {
        "lines": lines,
        "not_generated": not_generated,
        "summary": summary,
    }


def _evaluate_line_status(
    *,
    amt_local: Decimal,
    pay_ccy: str,
    mapping: dict[str, Any] | None,
    scope: str,
    blocking_exs: list[dict[str, Any]],
    source_approved: bool,
    source_unapproved_reason: str,
    is_leaver: bool,
    p1: str,
    excluded_decision_id: str | None,
) -> tuple[str, list[str]]:
    # 1. Rejected
    if mapping is None:
        return "Rejected", ["No payroll mapping for (Country, Worker Type, Pay Frequency, Payment Code)"]
    if amt_local < Decimal("0"):
        return "Rejected", ["Negative payroll amount"]

    # 2. Hold
    reasons: list[str] = []
    for ex in blocking_exs:
        ex_scope = ex.get("scope", "ALL")
        if ex_scope == "ALL" or ex_scope == scope:
            reasons.append(f"Blocking exception {ex['exception_id']} ({ex['code']})")
    if mapping["payment_currency"] and pay_ccy and pay_ccy != mapping["payment_currency"]:
        reasons.append(f"Pay currency '{pay_ccy}' differs from payment currency '{mapping['payment_currency']}'")
    if not source_approved:
        reasons.append(source_unapproved_reason)
    if is_leaver and p1 == "HOLD":
        reasons.append("Leaver eligibility policy P1=HOLD")
    if excluded_decision_id:
        reasons.append(f"Excluded by decision {excluded_decision_id}")

    if reasons:
        return "Hold", reasons

    # 3. Ready
    return "Ready", []


def _summarize_payroll(lines: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {"Ready": 0, "Hold": 0, "Rejected": 0}
    usd_totals = {"Ready": Decimal("0"), "Hold": Decimal("0"), "Rejected": Decimal("0")}
    by_status_currency: dict[str, dict[str, dict[str, Any]]] = {
        "Ready": {},
        "Hold": {},
        "Rejected": {},
    }
    by_currency: dict[str, Decimal] = {}

    for line in lines:
        st = line["status"]
        ccy = line["pay_currency"]
        amt = line["amount_local"]
        usd = line["amount_usd"] or Decimal("0")
        counts[st] += 1
        usd_totals[st] += usd
        by_currency[ccy] = by_currency.get(ccy, Decimal("0")) + amt
        bucket = by_status_currency[st].setdefault(ccy, {"count": 0, "amount_local": Decimal("0"), "amount_usd": Decimal("0")})
        bucket["count"] += 1
        bucket["amount_local"] += amt
        bucket["amount_usd"] += usd

    return {
        "total_lines": len(lines),
        "ready": counts["Ready"],
        "hold": counts["Hold"],
        "rejected": counts["Rejected"],
        "ready_usd": _q2(usd_totals["Ready"]),
        "hold_usd": _q2(usd_totals["Hold"]),
        "rejected_usd": _q2(usd_totals["Rejected"]),
        "total_usd": _q2(usd_totals["Ready"] + usd_totals["Hold"] + usd_totals["Rejected"]),
        "by_currency": {k: _q2(v) for k, v in by_currency.items()},
        "by_status_currency": by_status_currency,
    }


PAYROLL_CSV_COLUMNS = [
    "Line ID",
    "Row Key",
    "Employee ID",
    "Country",
    "Game Team",
    "Payment Code",
    "Milestone",
    "Amount (Local)",
    "Pay Currency",
    "Amount (USD)",
    "Payroll Period",
    "Cutoff Date",
    "Payment Date",
    "Payment Currency",
    "Required Approval",
    "Status",
    "Reason",
    "Release Control",
    "People Approver",
    "Finance Approver",
    "Game Approver",
    "Sign-off Date",
]


def write_payroll_csv(lines: list[dict[str, Any]], output_path: Path) -> None:
    """Write payroll_draft.csv with empty human sign-off columns."""
    with output_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(PAYROLL_CSV_COLUMNS)
        for line in lines:
            writer.writerow(
                [
                    line["line_id"],
                    line["row_key"],
                    line["employee_id"],
                    line["country"],
                    line["game_team"],
                    line["payment_code"],
                    line["milestone"],
                    f"{line['amount_local']:.2f}",
                    line["pay_currency"],
                    f"{line['amount_usd']:.2f}" if line["amount_usd"] is not None else "",
                    line["payroll_period"],
                    line["cutoff_date"],
                    line["payment_date"],
                    line["payment_currency"],
                    line["required_approval"],
                    line["status"],
                    line["reason"],
                    line["release_control"],
                    "",
                    "",
                    "",
                    "",
                ]
            )
