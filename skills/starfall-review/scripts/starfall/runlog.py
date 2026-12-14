"""Run state serialization (engine_state.json), run_log.json, and memory/run_history.csv."""

from __future__ import annotations

import csv
from datetime import date, datetime
from decimal import Decimal
import hashlib
import json
from pathlib import Path
from typing import Any

from . import MODEL_VERSION
from .io import LoadedData
from .policies import PolicyConfig
from .rules import ParsedRules

RUN_HISTORY_COLUMNS = [
    "run_id",
    "finished_at",
    "status",
    "inputs_hash",
    "forecast_incentive_usd",
    "ready",
    "hold",
    "rejected",
    "blocking",
    "warning",
    "info",
    "banner",
    "integrity",
    "notes_accepted",
    "notes_pending",
    "run_folder",
]


def json_default(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, set):
        return sorted(obj)
    raise TypeError(f"Not JSON serializable: {type(obj).__name__}")


def combined_inputs_hash(loaded: LoadedData) -> str:
    h = hashlib.sha256()
    for key in sorted(loaded.sources.keys()):
        h.update(f"{key}:{loaded.sources[key].sha256_before}\n".encode("utf-8"))
    return h.hexdigest()[:16]


def build_engine_state(
    *,
    run_id: str,
    loaded: LoadedData,
    rules: ParsedRules,
    policies: PolicyConfig,
    controls: dict[str, Any],
    engine_result: dict[str, Any],
    reconciliation: dict[str, Any],
    integrity_info: dict[str, Any],
    paths_dict: dict[str, str],
    decisions_applied: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build serializable engine_state.json (ZERO employee names)."""
    inputs_meta = {
        k: {
            "source": k,
            "file": src.filename,
            "sha256_before": src.sha256_before,
            "sha256_after": src.sha256_after,
            "rows": sum(src.row_counts.values()),
            "row_counts": src.row_counts,
        }
        for k, src in loaded.sources.items()
    }

    # Build authoritative amount_ref lookup table for brief and validator V4.
    amount_registry: dict[str, dict[str, Any]] = {}
    rep_ccy = rules.reporting_currency
    totals = engine_result["totals"]
    ps = engine_result["payroll"]["summary"]

    for tk in (
        "base_pay_usd",
        "target_bonus_usd",
        "forecast_bonus_usd",
        "target_milestone_usd",
        "forecast_milestone_usd",
        "forecast_incentive_usd",
        "provisional_incentive_usd",
        "annualized_equity_usd",
        "unattributed_equity_usd",
        "target_tdc_usd",
    ):
        amount_registry[f"totals.{tk}"] = {"amount": str(totals[tk]), "currency": rep_ccy}

    amount_registry["payroll.ready_usd"] = {"amount": str(ps["ready_usd"]), "currency": rep_ccy}
    amount_registry["payroll.hold_usd"] = {"amount": str(ps["hold_usd"]), "currency": rep_ccy}

    for env in engine_result["envelopes"]:
        amount_registry[f"envelope.{env['scope']}.envelope_usd"] = {"amount": str(env["envelope_usd"]), "currency": rep_ccy}
        amount_registry[f"envelope.{env['scope']}.forecast_usd"] = {"amount": str(env["forecast_usd"]), "currency": rep_ccy}

    for emp in engine_result["employees"]:
        rk = emp["row_key"]
        for fld in ("base_usd", "forecast_incentive_usd", "annualized_equity_usd", "target_tdc_usd"):
            if emp.get(fld) is not None:
                amount_registry[f"employee.{rk}.{fld}"] = {
                    "amount": f"{Decimal(str(emp[fld])):.2f}",
                    "currency": rep_ccy,
                }
        if emp.get("base_pay") is not None and emp.get("pay_currency"):
            amount_registry[f"employee.{rk}.base_pay"] = {
                "amount": f"{Decimal(str(emp['base_pay'])):.2f}",
                "currency": emp["pay_currency"],
            }

    # Hold USD per row_key from payroll lines
    hold_by_row: dict[str, Decimal] = {}
    for line in engine_result["payroll"]["lines"]:
        if line["status"] == "Hold" and line["amount_usd"] is not None:
            hold_by_row[line["row_key"]] = hold_by_row.get(line["row_key"], Decimal("0")) + line["amount_usd"]
    for rk, amt in hold_by_row.items():
        amount_registry[f"payroll.hold_usd.{rk}"] = {"amount": f"{amt:.2f}", "currency": rep_ccy}

    for ex in engine_result["exceptions"]:
        for ref_key, ref_obj in ex.get("evidence_amounts", {}).items():
            amount_registry[ref_key] = {
                "amount": str(ref_obj["amount"]),
                "currency": ref_obj["currency"],
            }

    # Build source row/field lookup for validator V7 (excluding employee names!)
    source_records: dict[str, dict[str, dict[str, Any]]] = {}
    for src_key, src in loaded.sources.items():
        source_records[src_key] = {}
        for sheet, rows in src.tables.items():
            for row in rows:
                rnum = str(row["_source_row"])
                clean_row = {
                    k: ("" if v is None else str(v))
                    for k, v in row.items()
                    if k not in ("_source_row", "Fictional Employee Name")
                }
                if sheet:
                    source_records[src_key][f"{sheet}:{rnum}"] = clean_row
                source_records[src_key][rnum] = clean_row

    return {
        "run_id": run_id,
        "model_version": MODEL_VERSION,
        "policy_version": policies.policy_version,
        "controls_version": controls["controls_version"],
        "folders": paths_dict,
        "integrity": integrity_info,
        "inputs": inputs_meta,
        "rules": rules.to_log_list(),
        "policies": policies.values,
        "totals": {k: v for k, v in totals.items() if not k.endswith("_raw")},
        "envelopes": engine_result["envelopes"],
        "salary_ranges": engine_result["salary_ranges"],
        "employees": engine_result["employees"],
        "milestone_lines": engine_result["milestone_lines"],
        "equity_rows": engine_result["equity_rows"],
        "exceptions": engine_result["exceptions"],
        "payroll_lines": engine_result["payroll"]["lines"],
        "payroll_summary": ps,
        "reconciliation": reconciliation,
        "decisions_applied": decisions_applied,
        "amount_registry": amount_registry,
        "source_records": source_records,
    }


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=json_default) + "\n", encoding="utf-8")


def append_run_history(memory_folder: Path, row: dict[str, Any]) -> Path:
    hist_path = memory_folder / "run_history.csv"
    hist_path.parent.mkdir(parents=True, exist_ok=True)
    exists = hist_path.is_file()
    with hist_path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=RUN_HISTORY_COLUMNS)
        if not exists:
            writer.writeheader()
        writer.writerow({k: row.get(k, "") for k in RUN_HISTORY_COLUMNS})
    return hist_path


def update_run_history_notes(memory_folder: Path, run_id: str, accepted: int, pending: int) -> None:
    hist_path = memory_folder / "run_history.csv"
    if not hist_path.is_file():
        return
    with hist_path.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    changed = False
    for r in rows:
        if r.get("run_id") == run_id:
            r["notes_accepted"] = str(accepted)
            r["notes_pending"] = str(pending)
            changed = True
    if changed:
        with hist_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=RUN_HISTORY_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)


def find_latest_run_folder(results_folder: Path, memory_folder: Path | None = None) -> Path | None:
    if memory_folder is not None:
        hist_path = memory_folder / "run_history.csv"
        if hist_path.is_file():
            with hist_path.open("r", encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
            for r in reversed(rows):
                if r.get("status") == "OK":
                    p = Path(r.get("run_folder", ""))
                    if (p / "engine_state.json").is_file():
                        return p
    if results_folder.is_dir():
        candidates = sorted(
            (p for p in results_folder.iterdir() if p.is_dir() and (p / "engine_state.json").is_file()),
            key=lambda p: p.name,
            reverse=True,
        )
        if candidates:
            return candidates[0]
    return None
