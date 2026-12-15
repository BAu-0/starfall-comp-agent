"""Human decisions ledger (memory/decisions.csv) and in-memory corrections layer."""

from __future__ import annotations

import copy
import csv
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
from typing import Any

from .io import LoadedData, normalize_blank, parse_date, parse_decimal, parse_percent
from .rules import ParsedRules

DECISION_COLUMNS = [
    "decision_id",
    "recorded_at",
    "exception_key",
    "type",
    "source",
    "row",
    "field",
    "old_value",
    "new_value",
    "decided_by",
    "quote",
    "recorded_by_tool",
    "status",
    "applied_in_run",
    "note",
]

ALLOWED_DECISION_TYPES = {
    "CORRECT_VALUE",
    "EXCLUDE_FROM_PAYROLL",
    "KEEP_ON_HOLD",
    "ESCALATE",
}

CORRECTABLE_FIELDS: dict[str, tuple[str, str]] = {
    "Employee ID": ("roster", ""),
    "Compensation Level": ("roster", ""),
    "Currency": ("roster", ""),
    "Base Pay": ("roster", ""),
    "Hire Date": ("roster", ""),
    "Termination Date": ("roster", ""),
    "Worker Status": ("roster", ""),
    "Bonus Target Override": ("roster", ""),
    "Achievement Multiplier": ("incentives", "Game Milestones"),
    "Approval Status": ("incentives", "Game Milestones"),
}


SESSION_OPERATOR_FILENAME = "session_operator.json"
OPERATOR_DISCLAIMER = (
    "Illustrative demo control only: reviewer identity is registered once per session "
    "and resets on every new conversation. In production, identity is enforced via corporate SSO/RBAC."
)


def session_operator_path(memory_folder: Path) -> Path:
    return memory_folder / SESSION_OPERATOR_FILENAME


def set_session_operator(memory_folder: Path, operator_name: str) -> dict[str, str]:
    """Register the authorized reviewer for the current conversation session."""
    clean = (operator_name or "").strip()
    if not clean:
        raise ValueError("Session operator name cannot be empty.")
    payload = {
        "operator": clean,
        "set_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "disclaimer": OPERATOR_DISCLAIMER,
    }
    path = session_operator_path(memory_folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


def get_session_operator(memory_folder: Path) -> str | None:
    """Return the active session operator name if registered, else None."""
    path = session_operator_path(memory_folder)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        val = str(data.get("operator", "")).strip()
        return val if val else None
    except Exception:
        return None


def clear_session_operator(memory_folder: Path) -> bool:
    """Reset the active session operator (used when starting a new conversation)."""
    path = session_operator_path(memory_folder)
    if path.is_file():
        path.unlink()
        return True
    return False


def decisions_csv_path(memory_folder: Path) -> Path:
    return memory_folder / "decisions.csv"


def load_decisions(memory_folder: Path) -> list[dict[str, str]]:
    path = decisions_csv_path(memory_folder)
    if not path.is_file():
        return []
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def save_decisions(memory_folder: Path, rows: list[dict[str, str]]) -> Path:
    path = decisions_csv_path(memory_folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=DECISION_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in DECISION_COLUMNS})
    return path


def _validate_corrected_value(
    field: str,
    new_value: str,
    source_row: int,
    loaded: LoadedData,
    rules: ParsedRules,
) -> tuple[bool, str]:
    val = normalize_blank(new_value)
    if field == "Compensation Level":
        if val is None or str(val) not in rules.valid_levels:
            return False, f"Level '{new_value}' is not in Plan Rules valid levels ({sorted(rules.valid_levels)})."
        return True, ""

    if field == "Employee ID":
        if val is None:
            return False, "Employee ID cannot be blank."
        existing = {
            str(r.get("Employee ID") or "")
            for r in loaded.sources["roster"].tables[""]
            if r["_source_row"] != source_row
        }
        if str(val) in existing:
            return False, f"Employee ID '{val}' already exists on another roster row."
        return True, ""

    if field == "Currency":
        if val is None or str(val) not in rules.fx_per_reporting:
            return False, f"Currency '{new_value}' is not configured in Finance Guardrails FX rates."
        return True, ""

    if field == "Base Pay":
        dec, err = parse_decimal(val)
        if err or dec is None or dec <= Decimal("0"):
            return False, f"Base Pay must be a positive number (got '{new_value}')."
        return True, ""

    if field in ("Hire Date", "Termination Date"):
        if field == "Termination Date" and val is None:
            return True, ""
        dt, err = parse_date(val)
        if err or dt is None:
            return False, f"Invalid date for {field}: '{new_value}'."
        return True, ""

    if field == "Worker Status":
        allowed = {"Active", "Terminated", "On Leave", "Leave"}
        if val not in allowed:
            return False, f"Worker Status '{new_value}' not in {sorted(allowed)}."
        return True, ""

    if field == "Bonus Target Override":
        if val is None:
            return True, ""
        dec, err = parse_percent(val)
        if err or dec is None or dec < Decimal("0") or dec > Decimal("1"):
            return False, f"Bonus Target Override must be in [0, 1] (got '{new_value}')."
        return True, ""

    if field == "Achievement Multiplier":
        dec, err = parse_decimal(val)
        if err or dec is None or dec < Decimal("0"):
            return False, f"Achievement Multiplier must be >= 0 (got '{new_value}')."
        return True, ""

    if field == "Approval Status":
        if val is None:
            return False, "Approval Status cannot be blank."
        return True, ""

    return False, f"Field '{field}' is not correctable."


def _extract_target_row(exception: dict[str, Any]) -> int | None:
    rk = exception.get("row_key")
    if rk and isinstance(rk, str) and rk.startswith("R") and rk[1:].isdigit():
        return int(rk[1:])
    src_rows = exception.get("source_rows") or []
    if len(src_rows) == 1:
        return int(src_rows[0])
    return None


def record_decision(
    *,
    memory_folder: Path,
    latest_exceptions: list[dict[str, Any]],
    loaded: LoadedData,
    rules: ParsedRules,
    exception_key: str,
    decision_type: str,
    decided_by: str,
    quote: str,
    field: str | None = None,
    new_value: str | None = None,
    row_override: int | None = None,
    recorded_by_tool: str = "cli",
) -> tuple[bool, dict[str, str], str]:
    """Validate and record a human decision in memory/decisions.csv."""
    active_operator = get_session_operator(memory_folder)
    by_clean = (decided_by or "").strip()
    if active_operator:
        if not by_clean:
            by_clean = active_operator
        elif by_clean.lower() != active_operator.lower():
            return (
                False,
                {},
                f"Rejected: active session reviewer is '{active_operator}'. "
                f"'{by_clean}' is not authorized to record modifications in this session "
                "(illustrative demo control; resets on a new conversation; SSO/RBAC in production).",
            )
    quote_clean = (quote or "").strip()
    if not by_clean:
        return False, {}, "Rejected: --by (human decision-maker name) is required."
    if not quote_clean:
        return False, {}, "Rejected: --quote (user's exact words) is required."
    if decision_type not in ALLOWED_DECISION_TYPES:
        return False, {}, f"Rejected: invalid --type '{decision_type}'. Allowed: {sorted(ALLOWED_DECISION_TYPES)}."

    matched_ex = next((e for e in latest_exceptions if e["key"] == exception_key), None)
    if matched_ex is None:
        return False, {}, f"Rejected: exception key '{exception_key}' not found in the latest run."

    existing = load_decisions(memory_folder)
    next_id = f"D-{len(existing) + 1:03d}"
    recorded_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    target_row = row_override if row_override is not None else _extract_target_row(matched_ex)
    source_key = ""
    sheet_name = ""
    old_val = ""
    status = "ACTIVE"
    note = ""

    if decision_type == "CORRECT_VALUE":
        if not field or new_value is None:
            return False, {}, "Rejected: CORRECT_VALUE requires both --field and --value."
        if field not in CORRECTABLE_FIELDS:
            return False, {}, f"Rejected: field '{field}' is not in the correctable field allowlist."
        source_key, sheet_name = CORRECTABLE_FIELDS[field]
        if target_row is None:
            return False, {}, f"Rejected: unable to determine target source row for exception '{exception_key}'."
        table = loaded.sources[source_key].tables[sheet_name]
        row_obj = next((r for r in table if r["_source_row"] == target_row), None)
        if row_obj is None:
            return False, {}, f"Rejected: source row {target_row} not found in {source_key}."
        old_val = "" if row_obj.get(field) is None else str(row_obj.get(field))

        ok, err_reason = _validate_corrected_value(field, new_value, target_row, loaded, rules)
        if not ok:
            status = "INVALID"
            note = err_reason
    else:
        source_key = "roster" if matched_ex.get("row_key") else matched_ex.get("source_file", "")
        field = field or matched_ex.get("field", "")

    # Supersede older ACTIVE decision on same (exception_key, field) when new one is ACTIVE
    if status == "ACTIVE":
        for prev in existing:
            if (
                prev.get("status") == "ACTIVE"
                and prev.get("exception_key") == exception_key
                and prev.get("field") == (field or "")
            ):
                prev["status"] = "SUPERSEDED"
                prev["note"] = (prev.get("note", "") + f" Superseded by {next_id}.").strip()

    new_row = {
        "decision_id": next_id,
        "recorded_at": recorded_at,
        "exception_key": exception_key,
        "type": decision_type,
        "source": source_key,
        "row": str(target_row) if target_row is not None else "",
        "field": field or "",
        "old_value": old_val,
        "new_value": "" if new_value is None else str(new_value),
        "decided_by": by_clean,
        "quote": quote_clean,
        "recorded_by_tool": recorded_by_tool,
        "status": status,
        "applied_in_run": "",
        "note": note,
    }
    existing.append(new_row)
    save_decisions(memory_folder, existing)

    if status == "INVALID":
        return False, new_row, f"Recorded as INVALID ({next_id}): {note}"
    return True, new_row, f"Recorded {next_id} ({decision_type}) by {by_clean}."


def apply_active_decisions(
    *,
    loaded: LoadedData,
    memory_folder: Path,
    run_id: str,
) -> tuple[LoadedData, list[dict[str, Any]], dict[str, str]]:
    """Apply ACTIVE human decisions in memory without mutating source files."""
    decisions = load_decisions(memory_folder)
    active = [d for d in decisions if d.get("status") == "ACTIVE"]
    if not active:
        return loaded, [], {}

    working = copy.deepcopy(loaded)
    applied_log: list[dict[str, Any]] = []
    excluded_row_keys: dict[str, str] = {}
    changed_csv = False

    for dec in decisions:
        if dec.get("status") != "ACTIVE":
            continue
        dtype = dec["type"]
        did = dec["decision_id"]
        if dtype == "CORRECT_VALUE":
            fld = dec["field"]
            if fld not in CORRECTABLE_FIELDS:
                continue
            src_key, sh_name = CORRECTABLE_FIELDS[fld]
            row_num = int(dec["row"]) if dec.get("row", "").isdigit() else None
            if row_num is None:
                continue
            table = working.sources[src_key].tables[sh_name]
            target = next((r for r in table if r["_source_row"] == row_num), None)
            if target is not None:
                target[fld] = normalize_blank(dec["new_value"])
                applied_log.append(
                    {
                        "decision_id": did,
                        "key": dec["exception_key"],
                        "type": dtype,
                        "source": src_key,
                        "row": row_num,
                        "field": fld,
                        "old_value": dec["old_value"],
                        "new_value": dec["new_value"],
                        "by": dec["decided_by"],
                        "at": dec["recorded_at"],
                        "effect_summary": f"Set {src_key} row {row_num} '{fld}' from '{dec['old_value']}' to '{dec['new_value']}' (in memory).",
                    }
                )
                dec["applied_in_run"] = run_id
                changed_csv = True
        elif dtype == "EXCLUDE_FROM_PAYROLL":
            row_num = int(dec["row"]) if dec.get("row", "").isdigit() else None
            if row_num is not None:
                rk = f"R{row_num}"
                excluded_row_keys[rk] = did
                applied_log.append(
                    {
                        "decision_id": did,
                        "key": dec["exception_key"],
                        "type": dtype,
                        "row": row_num,
                        "field": dec.get("field", ""),
                        "new_value": "EXCLUDE_FROM_PAYROLL",
                        "by": dec["decided_by"],
                        "at": dec["recorded_at"],
                        "effect_summary": f"Placed all payroll lines for {rk} on Hold per {did}.",
                    }
                )
                dec["applied_in_run"] = run_id
                changed_csv = True
        elif dtype in ("KEEP_ON_HOLD", "ESCALATE"):
            applied_log.append(
                {
                    "decision_id": did,
                    "key": dec["exception_key"],
                    "type": dtype,
                    "field": dec.get("field", ""),
                    "new_value": dtype,
                    "by": dec["decided_by"],
                    "at": dec["recorded_at"],
                    "effect_summary": f"Recorded human disposition {dtype} by {dec['decided_by']} (numbers unchanged).",
                }
            )
            dec["applied_in_run"] = run_id
            changed_csv = True

    if changed_csv:
        save_decisions(memory_folder, decisions)

    return working, applied_log, excluded_row_keys


def export_working_copies(
    *,
    loaded_working: LoadedData,
    decisions_applied: list[dict[str, Any]],
    run_folder: Path,
) -> list[str]:
    """Write name-free adjusted working copies inside <run_folder>/working_copies/ when corrections were applied."""
    correct_decisions = [d for d in decisions_applied if d.get("type") == "CORRECT_VALUE"]
    if not correct_decisions:
        return []

    wc_dir = run_folder / "working_copies"
    wc_dir.mkdir(parents=True, exist_ok=True)
    exported: list[str] = []

    touched_sources = sorted({d["source"] for d in correct_decisions if d.get("source")})
    for src_key in touched_sources:
        src = loaded_working.sources.get(src_key)
        if src is None:
            continue
        if src_key == "roster":
            rows = src.tables.get("", [])
            headers = [h for h in src.headers_by_sheet.get("", []) if h != "Fictional Employee Name"]
            out_file = wc_dir / f"{Path(src.filename).stem}_adjusted.csv"
            with out_file.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(["Source Row", *headers])
                for r in rows:
                    writer.writerow([r["_source_row"], *["" if r.get(h) is None else r.get(h) for h in headers]])
            exported.append(out_file.name)
        elif src_key == "incentives":
            rows = src.tables.get("Game Milestones", [])
            headers = list(src.headers_by_sheet.get("Game Milestones", []))
            out_file = wc_dir / f"{Path(src.filename).stem}_Game_Milestones_adjusted.csv"
            with out_file.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(["Source Row", *headers])
                for r in rows:
                    writer.writerow([r["_source_row"], *["" if r.get(h) is None else r.get(h) for h in headers]])
            exported.append(out_file.name)

    readme = wc_dir / "README.txt"
    lines = [
        "Starfall Working Copies (Adjusted Inputs)",
        "=========================================",
        "Original source files in data_folder (input/) are NEVER modified (verified by RC-16 SHA-256 hashes).",
        "These name-free working copies reflect the active human corrections applied in memory for this run:",
        "",
    ]
    for d in correct_decisions:
        lines.append(f"- {d['decision_id']} (by {d['by']} at {d['at']}): {d['effect_summary']}")
    readme.write_text("\n".join(lines) + "\n", encoding="utf-8")
    exported.append(readme.name)
    return exported
