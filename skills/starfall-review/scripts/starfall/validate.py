"""Mechanical one-pass validator (V1-V11) for agent notes.json."""

from __future__ import annotations

import csv
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
from typing import Any

from .io import discover_sources, load_sources

VALID_WORKBOOK_TABS = {
    "Start Here",
    "Executive Summary",
    "Assumptions",
    "Data Flow",
    "Salary Ranges",
    "Employee Calc",
    "Milestone Detail",
    "Equity Detail",
    "Payroll Draft",
    "Exceptions",
    "Reconciliation",
    "Cross-Check",
    "Policy Impact",
    "Run Log",
}

PROPOSED_CHANGES_COLUMNS = [
    "change_id",
    "exception_key",
    "source",
    "row",
    "field",
    "current",
    "proposed",
    "reason",
    "proposed_by",
    "status",
    "decided_by",
    "decided_at",
]

NEGATION_PREFIX = re.compile(
    r"(?:not|never|un|no|none|nothing(?:\s+has\s+been|\s+is)?|neither|until|before|cannot\s+be|must\s+not\s+be|awaiting|pending|requires?)\s+$",
    re.IGNORECASE,
)


def _word_count(text: str) -> int:
    return len(re.findall(r"\S+", text or ""))


def _has_forbidden_assertion(text: str, forbidden_phrases: list[str]) -> list[str]:
    found: list[str] = []
    if not text:
        return found
    for phrase in forbidden_phrases:
        pattern = re.compile(rf"\b{re.escape(phrase)}\b", re.IGNORECASE)
        for m in pattern.finditer(text):
            prefix = text[max(0, m.start() - 32) : m.start()]
            if NEGATION_PREFIX.search(prefix):
                continue
            found.append(phrase)
            break
    return found


def _load_roster_names_for_v9(data_folder: Path) -> list[str]:
    """Read fictional employee names directly from data_folder for V9 privacy verification."""
    try:
        disc = discover_sources(data_folder)
        loaded = load_sources(disc)
        names: list[str] = []
        for row in loaded.sources["roster"].tables[""]:
            val = row.get("Fictional Employee Name")
            if val and isinstance(val, str) and len(val.strip()) >= 3:
                names.append(val.strip())
        return names
    except Exception:
        return []


def _extract_allowed_numbers(brief: dict[str, Any]) -> set[Decimal]:
    """Collect every numeric value appearing in agent_brief.json (including % and counts)."""
    allowed: set[Decimal] = set()
    raw_text = json.dumps(brief)
    for token in re.findall(r"(?<![A-Za-z0-9_-])[-+]?\d[\d,]*(?:\.\d+)?%?", raw_text):
        cleaned = token.replace(",", "").rstrip("%")
        try:
            d = Decimal(cleaned)
            allowed.add(d)
            allowed.add(abs(d))
            allowed.add(d.quantize(Decimal("1")))
            allowed.add(d.quantize(Decimal("0.1")))
            allowed.add(d.quantize(Decimal("0.01")))
        except InvalidOperation:
            continue
    return allowed


def _check_v8_numbers(text: str, allowed_numbers: set[Decimal], tol: Decimal = Decimal("0.05")) -> list[str]:
    """Check every standalone numeric claim in narrative text against allowed brief numbers."""
    if not text:
        return []
    # Mask non-claim tokens: ISO dates, alphanumeric IDs/codes, day labels, row labels, semver
    cleaned = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", " ", text)
    cleaned = re.sub(r"\b[A-Z]{1,4}(?:-[A-Z0-9]+)*\d+\b", " ", cleaned)
    cleaned = re.sub(r"\b\d+-Day\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\brows?\s+\d+(?:\s*(?:,|and|-)\s*\d+)*", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bv\d+\.\d+(?:\.\d+)?\b", " ", cleaned, flags=re.IGNORECASE)

    unverified: list[str] = []
    for m in re.finditer(r"(?<![A-Za-z0-9_])(?:\$|USD\s*|MXN\s*)?([-+]?\d[\d,]*(?:\.\d+)?)(%?)", cleaned):
        num_str = m.group(1).replace(",", "")
        try:
            val = Decimal(num_str)
        except InvalidOperation:
            continue
        if any(abs(val - a) <= tol or abs(abs(val) - a) <= tol for a in allowed_numbers):
            continue
        unverified.append(m.group(0).strip())
    return unverified


def validate_notes(
    *,
    run_folder: Path,
    engine_state: dict[str, Any],
    brief: dict[str, Any],
    controls: dict[str, Any],
    data_folder: Path,
) -> dict[str, Any]:
    """Validate <run_folder>/notes.json against V1-V11. Never modifies notes.json."""
    notes_path = run_folder / "notes.json"
    agent_cfg = controls["agent"]
    allowed_owners = set(controls["owners"].keys())
    forbidden_phrases = list(agent_cfg["forbidden_phrases"])
    amount_tol = Decimal(str(agent_cfg["amount_tolerance"]))
    allowed_priorities = set(agent_cfg["priorities"])
    max_finding = int(agent_cfg["max_finding_words"])
    max_question = int(agent_cfg["max_question_words"])
    max_ceo = int(agent_cfg["max_ceo_summary_words"])

    target_exceptions = [
        e for e in engine_state["exceptions"] if e["severity"] in ("Blocking", "Warning")
    ]
    ex_by_id = {e["exception_id"]: e for e in target_exceptions}
    all_ex_ids = {e["exception_id"] for e in engine_state["exceptions"]}
    amount_registry = engine_state["amount_registry"]
    source_records = engine_state.get("source_records", {})

    # Map filename -> source_key and valid row numbers
    file_to_source: dict[str, str] = {}
    valid_rows_by_source: dict[str, set[int]] = {}
    for skey, meta in engine_state["inputs"].items():
        file_to_source[meta["file"]] = skey
        file_to_source[skey] = skey
        row_set = {1}
        for rkey in source_records.get(skey, {}).keys():
            if rkey.isdigit():
                row_set.add(int(rkey))
            elif ":" in rkey and rkey.rsplit(":", 1)[1].isdigit():
                row_set.add(int(rkey.rsplit(":", 1)[1]))
        valid_rows_by_source[skey] = row_set

    def all_pending_result(v1_reason: str, failed_code: str = "V1", author_tool: str = "") -> dict[str, Any]:
        pending = [
            {
                "exception_id": e["exception_id"],
                "key": e["key"],
                "severity": e["severity"],
                "reason": v1_reason,
                "failed_checks": [failed_code],
            }
            for e in target_exceptions
        ]
        result = {
            "run_id": engine_state["run_id"],
            "author_tool": author_tool,
            "schema_valid": False if failed_code == "V1" else True,
            "notes": [],
            "pending_exceptions": pending,
            "proposed_changes": [],
            "change_summary": {"status": "UNVERIFIED", "items": [], "reason": v1_reason},
            "ceo_summary": {"status": "UNVERIFIED", "text": "", "reason": v1_reason},
            "summary": {
                "notes_total": 0,
                "accepted": 0,
                "rejected": 0,
                "pending": len(pending),
                "failed_checks_summary": {failed_code: len(pending) or 1},
            },
        }
        _write_proposed_changes_csv(run_folder / "proposed_changes.csv", [])
        return result

    # V1: file exists and valid schema
    if not notes_path.is_file():
        return all_pending_result("notes.json not found.", "V1")
    try:
        raw_text = notes_path.read_text(encoding="utf-8")
        payload = json.loads(raw_text)
    except Exception as exc:
        return all_pending_result(f"Invalid JSON in notes.json: {exc}", "V1")

    if not isinstance(payload, dict) or not isinstance(payload.get("notes"), list):
        return all_pending_result("notes.json does not match required schema (missing 'notes' list).", "V1")

    author_tool = str(payload.get("author_tool", "unknown"))

    # V9: No roster employee names anywhere in notes.json
    roster_names = _load_roster_names_for_v9(data_folder)
    raw_lower = raw_text.lower()
    leaked_names = [n for n in roster_names if n.lower() in raw_lower]
    if leaked_names:
        return all_pending_result(
            f"V9 privacy violation: employee name(s) appeared in notes.json ({len(leaked_names)} match(es)). All notes rejected.",
            "V9",
            author_tool=author_tool,
        )

    validated_notes: list[dict[str, Any]] = []
    accepted_ids: set[str] = set()
    proposed_changes_out: list[dict[str, Any]] = []
    failed_counter: dict[str, int] = {}

    def bump(code: str) -> None:
        failed_counter[code] = failed_counter.get(code, 0) + 1

    for idx, note in enumerate(payload["notes"]):
        if not isinstance(note, dict):
            bump("V1")
            validated_notes.append(
                {
                    "exception_id": f"UNKNOWN-{idx}",
                    "status": "REJECTED",
                    "failed_checks": ["V1"],
                    "reason": "Note entry is not a JSON object.",
                }
            )
            continue

        fails: list[str] = []
        reasons: list[str] = []
        ex_id = str(note.get("exception_id", ""))
        ex_key = str(note.get("key", ""))

        # V2: exception_id/key exists in this run
        ex_obj = ex_by_id.get(ex_id)
        if ex_obj is None:
            fails.append("V2")
            reasons.append(f"Exception ID '{ex_id}' does not exist in Blocking/Warning exceptions for this run.")
        elif ex_key and ex_key != ex_obj["key"]:
            fails.append("V2")
            reasons.append(f"Exception key '{ex_key}' does not match '{ex_obj['key']}' for {ex_id}.")

        # V3: every cited file/row and workbook ID exists
        cites = note.get("cite")
        if not isinstance(cites, list) or not cites:
            fails.append("V3")
            reasons.append("Missing citations list.")
        else:
            for cite in cites:
                if not isinstance(cite, dict):
                    fails.append("V3")
                    reasons.append("Malformed citation entry.")
                    continue
                if "file" in cite:
                    fname = str(cite["file"])
                    skey = file_to_source.get(fname)
                    if skey is None:
                        fails.append("V3")
                        reasons.append(f"Cited file '{fname}' does not exist in this run's inputs.")
                    else:
                        rows = cite.get("rows", [])
                        if not isinstance(rows, list):
                            fails.append("V3")
                            reasons.append(f"Invalid rows field for cited file '{fname}'.")
                        else:
                            valid_rows = valid_rows_by_source.get(skey, set())
                            bad_rows = [r for r in rows if not isinstance(r, int) or r not in valid_rows]
                            if bad_rows:
                                fails.append("V3")
                                reasons.append(f"Cited row(s) {bad_rows} do not exist in '{fname}'.")
                elif "workbook" in cite:
                    raw_tab = str(cite["workbook"]).strip()
                    tab = raw_tab.split("!", 1)[0].strip().strip("'")
                    cid = str(cite.get("id", ""))
                    if tab not in VALID_WORKBOOK_TABS:
                        fails.append("V3")
                        reasons.append(f"Cited workbook tab '{raw_tab}' does not exist.")
                    if cid.startswith("EX-") and cid not in all_ex_ids:
                        fails.append("V3")
                        reasons.append(f"Cited workbook exception ID '{cid}' does not exist.")
                else:
                    fails.append("V3")
                    reasons.append("Citation must contain 'file' or 'workbook'.")

        # V4: every amount equals engine value at amount_ref (+/- amount_tolerance) with same currency
        amounts = note.get("amounts", [])
        if not isinstance(amounts, list):
            fails.append("V4")
            reasons.append("'amounts' must be a list.")
        else:
            for item in amounts:
                if not isinstance(item, dict) or not all(k in item for k in ("amount", "currency", "amount_ref")):
                    fails.append("V4")
                    reasons.append("Amount entry missing amount, currency, or amount_ref.")
                    continue
                ref = str(item["amount_ref"])
                if ref not in amount_registry:
                    fails.append("V4")
                    reasons.append(f"Unknown amount_ref '{ref}'.")
                    continue
                expected_entry = amount_registry[ref]
                if str(item["currency"]) != expected_entry["currency"]:
                    fails.append("V4")
                    reasons.append(
                        f"Currency mismatch for {ref}: got '{item['currency']}', expected '{expected_entry['currency']}'."
                    )
                    continue
                try:
                    got_amt = Decimal(str(item["amount"]))
                    exp_amt = Decimal(str(expected_entry["amount"]))
                except InvalidOperation:
                    fails.append("V4")
                    reasons.append(f"Non-numeric amount '{item['amount']}' for {ref}.")
                    continue
                if abs(got_amt - exp_amt) > amount_tol:
                    fails.append("V4")
                    reasons.append(f"Amount mismatch for {ref}: got {got_amt}, engine has {exp_amt}.")

        # V5: owner in allowed list
        owner = str(note.get("owner", ""))
        if owner not in allowed_owners:
            fails.append("V5")
            reasons.append(f"Owner '{owner}' is not in allowed owners {sorted(allowed_owners)}.")

        priority = str(note.get("priority", ""))
        if priority not in allowed_priorities:
            fails.append("V1")
            reasons.append(f"Priority '{priority}' not in {sorted(allowed_priorities)}.")

        # V6: no forbidden phrases stated as fact
        for text_fld in ("finding", "why_it_matters", "recommendation"):
            bad_phrases = _has_forbidden_assertion(str(note.get(text_fld, "")), forbidden_phrases)
            if bad_phrases:
                fails.append("V6")
                reasons.append(f"Forbidden action phrase(s) {bad_phrases} in '{text_fld}'.")

        # V10: word limits
        if _word_count(str(note.get("finding", ""))) > max_finding:
            fails.append("V10")
            reasons.append(f"'finding' exceeds {max_finding} words.")
        if _word_count(str(note.get("why_it_matters", ""))) > max_finding:
            fails.append("V10")
            reasons.append(f"'why_it_matters' exceeds {max_finding} words.")
        if _word_count(str(note.get("question", ""))) > max_question:
            fails.append("V10")
            reasons.append(f"'question' exceeds {max_question} words.")
        if _word_count(str(note.get("recommendation", ""))) > max_question:
            fails.append("V10")
            reasons.append(f"'recommendation' exceeds {max_question} words.")

        # V7: proposed_change validation (drop change, keep note)
        prop_change = note.get("proposed_change")
        validated_prop: dict[str, Any] | None = None
        prop_drop_reason = ""
        if prop_change is not None:
            if not isinstance(prop_change, dict):
                prop_drop_reason = "V7: proposed_change is not an object."
                bump("V7")
            else:
                psrc = str(prop_change.get("source", ""))
                prow = prop_change.get("row")
                pfld = str(prop_change.get("field", ""))
                pcur = "" if prop_change.get("current") is None else str(prop_change.get("current"))
                src_tbl = source_records.get(psrc, {})
                rec_match = src_tbl.get(str(prow)) if prow is not None else None
                if rec_match is None or pfld not in rec_match:
                    prop_drop_reason = f"V7: proposed_change target ({psrc}, row {prow}, field '{pfld}') not found."
                    bump("V7")
                elif str(rec_match[pfld]) != pcur:
                    prop_drop_reason = (
                        f"V7: proposed_change current='{pcur}' does not match actual data '{rec_match[pfld]}'."
                    )
                    bump("V7")
                else:
                    validated_prop = {
                        "source": psrc,
                        "row": prow,
                        "field": pfld,
                        "current": pcur,
                        "proposed": str(prop_change.get("proposed", "")),
                        "reason": str(prop_change.get("reason", "")),
                    }

        uniq_fails = sorted(set(fails))
        for fcode in uniq_fails:
            bump(fcode)

        status = "ACCEPTED" if not uniq_fails else "REJECTED"
        if status == "ACCEPTED" and ex_obj is not None:
            accepted_ids.add(ex_id)
            if validated_prop is not None:
                cid = f"PC-{len(proposed_changes_out) + 1:03d}"
                proposed_changes_out.append(
                    {
                        "change_id": cid,
                        "exception_key": ex_obj["key"],
                        "source": validated_prop["source"],
                        "row": validated_prop["row"],
                        "field": validated_prop["field"],
                        "current": validated_prop["current"],
                        "proposed": validated_prop["proposed"],
                        "reason": validated_prop["reason"],
                        "proposed_by": f"agent ({author_tool})",
                        "status": "Pending",
                        "decided_by": "",
                        "decided_at": "",
                    }
                )

        validated_notes.append(
            {
                "exception_id": ex_id,
                "key": ex_obj["key"] if ex_obj else ex_key,
                "status": status,
                "failed_checks": uniq_fails,
                "reason": "; ".join(reasons) if reasons else ("OK" + (f" ({prop_drop_reason})" if prop_drop_reason else "")),
                "note": {
                    **note,
                    "proposed_change": validated_prop,
                }
                if status == "ACCEPTED"
                else None,
            }
        )

    # V6 + V8 + V10 on change_summary and ceo_summary
    allowed_numbers = _extract_allowed_numbers(brief)

    raw_change_items = payload.get("change_summary", [])
    if not isinstance(raw_change_items, list):
        change_res = {"status": "UNVERIFIED", "items": [], "reason": "V1: change_summary must be a list."}
        bump("V1")
    else:
        cs_text = " ".join(str(x) for x in raw_change_items)
        bad_cs_v6 = _has_forbidden_assertion(cs_text, forbidden_phrases)
        bad_cs_v8 = _check_v8_numbers(cs_text, allowed_numbers)
        if bad_cs_v6:
            bump("V6")
            change_res = {"status": "UNVERIFIED", "items": [], "reason": f"V6: forbidden phrase(s) {bad_cs_v6}."}
        elif bad_cs_v8:
            bump("V8")
            change_res = {"status": "UNVERIFIED", "items": [], "reason": f"V8: unverified number(s) {bad_cs_v8}."}
        else:
            change_res = {"status": "ACCEPTED", "items": [str(x) for x in raw_change_items], "reason": "OK"}

    raw_ceo = str(payload.get("ceo_summary", "")).strip()
    bad_ceo_v6 = _has_forbidden_assertion(raw_ceo, forbidden_phrases)
    bad_ceo_v8 = _check_v8_numbers(raw_ceo, allowed_numbers)
    if not raw_ceo:
        ceo_res = {"status": "UNVERIFIED", "text": "", "reason": "V1: missing ceo_summary."}
    elif bad_ceo_v6:
        bump("V6")
        ceo_res = {"status": "UNVERIFIED", "text": "", "reason": f"V6: forbidden phrase(s) {bad_ceo_v6}."}
    elif bad_ceo_v8:
        bump("V8")
        ceo_res = {"status": "UNVERIFIED", "text": "", "reason": f"V8: unverified number(s) {bad_ceo_v8}."}
    elif _word_count(raw_ceo) > max_ceo:
        bump("V10")
        ceo_res = {"status": "UNVERIFIED", "text": "", "reason": f"V10: ceo_summary exceeds {max_ceo} words."}
    else:
        ceo_res = {"status": "ACCEPTED", "text": raw_ceo, "reason": "OK"}

    # V11: every Blocking/Warning exception without an accepted note -> Pending human review
    rej_by_id = {n["exception_id"]: n for n in validated_notes if n["status"] == "REJECTED"}
    pending_exceptions: list[dict[str, Any]] = []
    for ex in target_exceptions:
        eid = ex["exception_id"]
        if eid not in accepted_ids:
            if eid in rej_by_id:
                pending_exceptions.append(
                    {
                        "exception_id": eid,
                        "key": ex["key"],
                        "severity": ex["severity"],
                        "reason": rej_by_id[eid]["reason"],
                        "failed_checks": rej_by_id[eid]["failed_checks"],
                    }
                )
            else:
                bump("V11")
                pending_exceptions.append(
                    {
                        "exception_id": eid,
                        "key": ex["key"],
                        "severity": ex["severity"],
                        "reason": "V11: no note submitted for this exception.",
                        "failed_checks": ["V11"],
                    }
                )

    _write_proposed_changes_csv(run_folder / "proposed_changes.csv", proposed_changes_out)

    accepted_count = len(accepted_ids)
    rejected_count = sum(1 for n in validated_notes if n["status"] == "REJECTED")
    return {
        "run_id": engine_state["run_id"],
        "author_tool": author_tool,
        "schema_valid": True,
        "notes": validated_notes,
        "pending_exceptions": pending_exceptions,
        "proposed_changes": proposed_changes_out,
        "change_summary": change_res,
        "ceo_summary": ceo_res,
        "summary": {
            "notes_total": len(validated_notes),
            "accepted": accepted_count,
            "rejected": rejected_count,
            "pending": len(pending_exceptions),
            "failed_checks_summary": failed_counter,
        },
    }


def _write_proposed_changes_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=PROPOSED_CHANGES_COLUMNS)
        writer.writeheader()
        for r in rows:
            writer.writerow({k: r.get(k, "") for k in PROPOSED_CHANGES_COLUMNS})
