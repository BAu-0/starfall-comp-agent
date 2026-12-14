"""Run-over-run Change Report comparing current run against latest completed prior run."""

from __future__ import annotations

import csv
from decimal import Decimal
import json
from pathlib import Path
from typing import Any


def _find_previous_state(memory_folder: Path, current_run_id: str) -> tuple[str | None, dict[str, Any] | None]:
    hist_path = memory_folder / "run_history.csv"
    if not hist_path.is_file():
        return None, None
    with hist_path.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in reversed(rows):
        if row.get("run_id") == current_run_id:
            continue
        if row.get("status") != "OK":
            continue
        folder = Path(row.get("run_folder", ""))
        state_path = folder / "engine_state.json"
        if state_path.is_file():
            try:
                return row["run_id"], json.loads(state_path.read_text(encoding="utf-8"))
            except Exception:
                continue
    return None, None


def _dec(val: Any) -> Decimal:
    if val is None or val == "":
        return Decimal("0")
    return Decimal(str(val))


def build_change_report(
    *,
    memory_folder: Path,
    current_run_id: str,
    current_state: dict[str, Any],
) -> tuple[dict[str, Any], str]:
    """Compare current_state to previous completed run and return (changes_dict, markdown_text)."""
    prev_run_id, prev_state = _find_previous_state(memory_folder, current_run_id)
    if prev_run_id is None or prev_state is None:
        changes = {
            "previous_run_id": None,
            "is_first_run": True,
            "inputs_changed": [],
            "inputs_unchanged": sorted(current_state["inputs"].keys()),
            "rules_changed": [],
            "totals_delta": {},
            "employees_added": [],
            "employees_removed": [],
            "employee_changes": [],
            "new_exceptions": [],
            "cleared_exceptions": [],
            "unchanged_exceptions_count": len(current_state["exceptions"]),
            "payroll_status_changes": [],
            "unchanged_summary": ["First run — no prior completed run to compare."],
        }
        md = (
            f"# Change Report — Run {current_run_id}\n\n"
            "First run — no comparison available.\n"
        )
        return changes, md

    # 1. Inputs comparison
    inputs_changed: list[dict[str, Any]] = []
    inputs_unchanged: list[str] = []
    for key in sorted(set(prev_state["inputs"].keys()) | set(current_state["inputs"].keys())):
        p_in = prev_state["inputs"].get(key, {})
        c_in = current_state["inputs"].get(key, {})
        if p_in.get("sha256_before") != c_in.get("sha256_before"):
            inputs_changed.append(
                {
                    "source": key,
                    "previous_file": p_in.get("file"),
                    "current_file": c_in.get("file"),
                    "previous_rows": p_in.get("rows"),
                    "current_rows": c_in.get("rows"),
                }
            )
        else:
            inputs_unchanged.append(key)

    # 2. Rules comparison
    prev_rules = {r["name"]: r["value"] for r in prev_state.get("rules", [])}
    curr_rules = {r["name"]: r["value"] for r in current_state.get("rules", [])}
    rules_changed: list[dict[str, Any]] = []
    for name in sorted(set(prev_rules.keys()) | set(curr_rules.keys())):
        if prev_rules.get(name) != curr_rules.get(name):
            rules_changed.append(
                {"rule": name, "before": prev_rules.get(name), "after": curr_rules.get(name)}
            )

    # 3. Totals comparison
    total_keys = [
        "forecast_incentive_usd",
        "forecast_bonus_usd",
        "forecast_milestone_usd",
        "annualized_equity_usd",
        "target_tdc_usd",
        "base_pay_usd",
    ]
    totals_delta: dict[str, dict[str, str]] = {}
    unchanged_totals: list[str] = []
    for k in total_keys:
        b = _dec(prev_state["totals"].get(k))
        a = _dec(current_state["totals"].get(k))
        d = a - b
        totals_delta[k] = {"before": f"{b:.2f}", "after": f"{a:.2f}", "delta": f"{d:+.2f}"}
        if d == Decimal("0"):
            unchanged_totals.append(k)

    # Payroll counts delta
    for k in ("ready", "hold", "rejected"):
        b = int(prev_state["payroll_summary"].get(k, 0))
        a = int(current_state["payroll_summary"].get(k, 0))
        totals_delta[f"payroll_{k}"] = {"before": str(b), "after": str(a), "delta": f"{a - b:+d}"}

    # 4. Employees comparison (use Employee ID + occurrence index to prevent row-shift false diffs)
    def index_employees(emp_list: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        counts: dict[str, int] = {}
        out: dict[str, dict[str, Any]] = {}
        for e in emp_list:
            eid = e.get("employee_id") or e["row_key"]
            counts[eid] = counts.get(eid, 0) + 1
            snap_key = f"{eid}#{counts[eid]}"
            out[snap_key] = e
        return out

    prev_emps = index_employees(prev_state["employees"])
    curr_emps = index_employees(current_state["employees"])

    employees_added = sorted(set(curr_emps.keys()) - set(prev_emps.keys()))
    employees_removed = sorted(set(prev_emps.keys()) - set(curr_emps.keys()))
    employee_changes: list[dict[str, Any]] = []
    for sk in sorted(set(prev_emps.keys()) & set(curr_emps.keys())):
        pe, ce = prev_emps[sk], curr_emps[sk]
        d_inc = _dec(ce.get("forecast_incentive_usd")) - _dec(pe.get("forecast_incentive_usd"))
        d_tdc = _dec(ce.get("target_tdc_usd")) - _dec(pe.get("target_tdc_usd"))
        if d_inc != 0 or d_tdc != 0 or pe.get("calc_status") != ce.get("calc_status"):
            employee_changes.append(
                {
                    "employee_key": sk,
                    "employee_id": ce.get("employee_id"),
                    "status_before": pe.get("calc_status"),
                    "status_after": ce.get("calc_status"),
                    "delta_forecast_incentive_usd": f"{d_inc:+.2f}",
                    "delta_target_tdc_usd": f"{d_tdc:+.2f}",
                }
            )
    employee_changes.sort(key=lambda x: abs(_dec(x["delta_forecast_incentive_usd"])), reverse=True)

    # 5. Exceptions comparison (by stable key)
    prev_ex = {e["key"]: e for e in prev_state["exceptions"]}
    curr_ex = {e["key"]: e for e in current_state["exceptions"]}
    new_exceptions = [
        {"key": k, "exception_id": curr_ex[k]["exception_id"], "severity": curr_ex[k]["severity"], "detail": curr_ex[k]["detail"]}
        for k in sorted(set(curr_ex.keys()) - set(prev_ex.keys()))
    ]
    cleared_exceptions = [
        {"key": k, "severity": prev_ex[k]["severity"], "detail": prev_ex[k]["detail"]}
        for k in sorted(set(prev_ex.keys()) - set(curr_ex.keys()))
    ]
    unchanged_ex_count = len(set(prev_ex.keys()) & set(curr_ex.keys()))

    # 6. Payroll line status changes (by employee_id + code + milestone)
    def index_lines(lines: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        seen: dict[str, int] = {}
        for l in lines:
            base_k = f"{l['employee_id']}|{l['payment_code']}|{l.get('milestone', '')}"
            seen[base_k] = seen.get(base_k, 0) + 1
            out[f"{base_k}#{seen[base_k]}"] = l
        return out

    prev_lines = index_lines(prev_state["payroll_lines"])
    curr_lines = index_lines(current_state["payroll_lines"])
    payroll_status_changes: list[dict[str, Any]] = []
    for lk in sorted(set(prev_lines.keys()) & set(curr_lines.keys())):
        pl, cl = prev_lines[lk], curr_lines[lk]
        if pl["status"] != cl["status"]:
            payroll_status_changes.append(
                {
                    "line_key": lk,
                    "employee_id": cl["employee_id"],
                    "payment_code": cl["payment_code"],
                    "milestone": cl.get("milestone", ""),
                    "before": pl["status"],
                    "after": cl["status"],
                    "amount_usd": str(cl.get("amount_usd", "")),
                }
            )

    unchanged_summary: list[str] = []
    if inputs_unchanged:
        unchanged_summary.append(f"Unchanged sources ({len(inputs_unchanged)}): {', '.join(inputs_unchanged)}")
    if not rules_changed:
        unchanged_summary.append("All Scopely business rules unchanged.")
    if unchanged_totals:
        unchanged_summary.append(f"Totals with zero delta: {', '.join(unchanged_totals)}")
    if (
        not inputs_changed
        and not rules_changed
        and not employees_added
        and not employees_removed
        and not employee_changes
        and not new_exceptions
        and not cleared_exceptions
        and not payroll_status_changes
    ):
        unchanged_summary.insert(0, "No changes detected versus previous completed run.")

    changes = {
        "previous_run_id": prev_run_id,
        "is_first_run": False,
        "inputs_changed": inputs_changed,
        "inputs_unchanged": inputs_unchanged,
        "rules_changed": rules_changed,
        "totals_delta": totals_delta,
        "employees_added": employees_added,
        "employees_removed": employees_removed,
        "employee_changes": employee_changes[:15],
        "new_exceptions": new_exceptions,
        "cleared_exceptions": cleared_exceptions,
        "unchanged_exceptions_count": unchanged_ex_count,
        "payroll_status_changes": payroll_status_changes,
        "unchanged_summary": unchanged_summary,
    }

    md_lines = [
        f"# Change Report — Run {current_run_id}",
        f"**Compared against previous completed run:** `{prev_run_id}`",
        "",
        "## 1. Input Files",
    ]
    if inputs_changed:
        for item in inputs_changed:
            md_lines.append(
                f"- **Changed `{item['source']}`:** `{item['previous_file']}` ({item['previous_rows']} rows) "
                f"-> `{item['current_file']}` ({item['current_rows']} rows)"
            )
    else:
        md_lines.append("- No input file hashes changed.")

    md_lines.extend(["", "## 2. Rules Changed"])
    if rules_changed:
        for rc in rules_changed:
            md_lines.append(f"- **{rc['rule']}:** `{rc['before']}` -> `{rc['after']}`")
    else:
        md_lines.append("- None.")

    md_lines.extend(["", "## 3. Totals & Payroll Delta", "| Metric | Before | After | Delta |", "|---|---:|---:|---:|"])
    for k, d in totals_delta.items():
        md_lines.append(f"| {k} | {d['before']} | {d['after']} | {d['delta']} |")

    md_lines.extend(["", "## 4. Employee Changes"])
    if employees_added:
        md_lines.append(f"- **Added:** {', '.join(employees_added)}")
    if employees_removed:
        md_lines.append(f"- **Removed:** {', '.join(employees_removed)}")
    if employee_changes:
        for ec in employee_changes[:10]:
            md_lines.append(
                f"- **{ec['employee_key']}:** status `{ec['status_before']}` -> `{ec['status_after']}`, "
                f"Δ forecast incentive `{ec['delta_forecast_incentive_usd']}` USD, "
                f"Δ Target TDC `{ec['delta_target_tdc_usd']}` USD"
            )
    if not employees_added and not employees_removed and not employee_changes:
        md_lines.append("- No employee-level changes.")

    md_lines.extend(["", "## 5. Exceptions & Payroll Status Changes"])
    md_lines.append(f"- New exceptions: {len(new_exceptions)} | Cleared exceptions: {len(cleared_exceptions)} | Unchanged: {unchanged_ex_count}")
    for ne in new_exceptions:
        md_lines.append(f"  - NEW [{ne['severity']}] `{ne['exception_id']}`: {ne['detail']}")
    for ce in cleared_exceptions:
        md_lines.append(f"  - CLEARED [{ce['severity']}]: {ce['detail']}")
    if payroll_status_changes:
        for ps in payroll_status_changes:
            md_lines.append(
                f"- Payroll line `{ps['employee_id']}` ({ps['payment_code']} {ps['milestone']}): "
                f"`{ps['before']}` -> `{ps['after']}` (USD {ps['amount_usd']})"
            )

    md_lines.extend(["", "## 6. What Did Not Change"])
    for item in unchanged_summary:
        md_lines.append(f"- {item}")

    return changes, "\n".join(md_lines) + "\n"
