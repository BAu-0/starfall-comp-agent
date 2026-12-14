"""Input file discovery, header-based identification, safe loading, and NaN normalization."""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import hashlib
import math
from pathlib import Path
from typing import Any
import openpyxl
import pandas as pd

from . import StopError

SUPPORTED_EXTENSIONS = {".csv", ".xlsx", ".xlsm"}
NEAR_MATCH_THRESHOLD = 0.70

SOURCE_SCHEMAS: dict[str, dict[str, Any]] = {
    "roster": {
        "kind": "csv",
        "sheets": {
            "": [
                "Employee ID",
                "Fictional Employee Name",
                "Country",
                "City",
                "Game Team",
                "Job Family",
                "Compensation Level",
                "Role Type",
                "Hire Date",
                "Termination Date",
                "Worker Status",
                "FTE",
                "Pay Frequency",
                "Base Pay",
                "Currency",
                "Bonus Plan",
                "Bonus Target Override",
            ]
        },
        "optional_sheets": [],
    },
    "market": {
        "kind": "excel",
        "sheets": {
            "Market Reference": [
                "Market",
                "Job Family",
                "Level",
                "P25",
                "P50",
                "P60",
                "P75",
                "P90",
                "Sample Size",
                "Data Confidence",
                "Currency",
                "Effective Date",
            ]
        },
        "optional_sheets": [],
    },
    "incentives": {
        "kind": "excel",
        "sheets": {
            "Annual Bonus Factors": [
                "Factor Type",
                "Key",
                "Factor",
                "Effective Date",
                "Result Version",
                "Approval Status",
            ],
            "Game Milestones": [
                "Game Team",
                "Milestone",
                "Weight",
                "Measurement Date",
                "Achievement Multiplier",
                "Approval Status",
                "Result Version",
            ],
            "Plan Rules": [
                "Rule",
                "Value",
                "Units",
                "Notes",
            ],
        },
        "optional_sheets": [],
    },
    "equity": {
        "kind": "csv",
        "sheets": {
            "": [
                "Employee ID",
                "Grant ID",
                "Grant Date",
                "Vesting Date",
                "Units",
                "Fictional Unit Value",
                "Vesting Status",
                "Cancellation Date",
                "Reporting Currency",
            ]
        },
        "optional_sheets": [],
    },
    "payroll": {
        "kind": "excel",
        "sheets": {
            "Payroll Mapping": [
                "Country",
                "Worker Type",
                "Pay Frequency",
                "Payroll Period",
                "Cutoff Date",
                "Payment Date",
                "Payment Currency",
                "Payment Code",
                "Required Approval",
                "File Status Field",
            ]
        },
        "optional_sheets": [],
    },
    "controls": {
        "kind": "excel",
        "sheets": {
            "CEO Direction": [
                "Direction",
                "Requirement",
                "Application Note",
            ],
            "Finance Guardrails": [
                "Input Type",
                "Scope",
                "Value",
                "Notes",
            ],
            "Data Dictionary": [
                "Field",
                "Source",
                "Definition",
                "Type / Currency",
                "Control Note",
            ],
        },
        "optional_sheets": ["AI Controls"],
    },
}


@dataclass
class DiscoveredSource:
    source_key: str
    path: Path
    kind: str
    headers_by_sheet: dict[str, list[str]]
    extra_columns: dict[str, list[str]] = field(default_factory=dict)
    present_optional_sheets: list[str] = field(default_factory=list)


@dataclass
class DiscoveryResult:
    sources: dict[str, DiscoveredSource]
    unmatched_files: list[str]
    extra_column_warnings: list[dict[str, Any]]


@dataclass
class LoadedSource:
    source_key: str
    path: Path
    filename: str
    sha256_before: str
    sha256_after: str | None
    tables: dict[str, list[dict[str, Any]]]
    headers_by_sheet: dict[str, list[str]]
    row_counts: dict[str, int]


@dataclass
class LoadedData:
    sources: dict[str, LoadedSource]
    unmatched_files: list[str]
    extra_column_warnings: list[dict[str, Any]]


def normalize_blank(val: Any) -> Any:
    """Normalize blank strings, whitespace-only values, NaN, and None to None."""
    if val is None:
        return None
    if isinstance(val, float) and math.isnan(val):
        return None
    try:
        if pd.isna(val):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(val, str):
        stripped = val.strip()
        return stripped if stripped != "" else None
    return val


def parse_date(val: Any) -> tuple[date | None, str | None]:
    """Parse a date cell to datetime.date. Blank values return (None, None)."""
    clean = normalize_blank(val)
    if clean is None:
        return None, None
    if isinstance(clean, datetime):
        return clean.date(), None
    if isinstance(clean, date):
        return clean, None
    if isinstance(clean, str):
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%Y-%m-%d %H:%M:%S"):
            try:
                return datetime.strptime(clean, fmt).date(), None
            except ValueError:
                continue
        try:
            return date.fromisoformat(clean[:10]), None
        except ValueError:
            return None, f"Unparseable date value: '{clean}'"
    return None, f"Unsupported date type: {type(clean).__name__}"


def parse_decimal(val: Any) -> tuple[Decimal | None, str | None]:
    """Parse a numeric cell to Decimal. Blank values return (None, None)."""
    clean = normalize_blank(val)
    if clean is None:
        return None, None
    if isinstance(clean, bool):
        return None, f"Boolean value is not numeric: {clean}"
    if isinstance(clean, Decimal):
        return (None, f"Non-finite decimal: {clean}") if not clean.is_finite() else (clean, None)
    if isinstance(clean, int):
        return Decimal(clean), None
    if isinstance(clean, float):
        if math.isnan(clean) or math.isinf(clean):
            return None, f"Non-finite float: {clean}"
        return Decimal(str(clean)), None
    if isinstance(clean, str):
        text = clean.replace(",", "").strip()
        try:
            dec = Decimal(text)
            if not dec.is_finite():
                return None, f"Non-finite numeric value: '{clean}'"
            return dec, None
        except InvalidOperation:
            return None, f"Unparseable numeric value: '{clean}'"
    return None, f"Unsupported numeric type: {type(clean).__name__}"


def parse_percent(val: Any) -> tuple[Decimal | None, str | None]:
    """Parse a percentage or fraction to Decimal fraction (e.g. '12%' -> 0.12, '0.12' -> 0.12)."""
    clean = normalize_blank(val)
    if clean is None:
        return None, None
    if isinstance(clean, str) and clean.endswith("%"):
        inner = clean[:-1].strip()
        dec, err = parse_decimal(inner)
        if err:
            return None, f"Unparseable percent value: '{clean}'"
        assert dec is not None
        return dec / Decimal("100"), None
    return parse_decimal(clean)


def sha256_file(path: Path) -> str:
    """Return hex SHA-256 digest of a file."""
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _inspect_csv_headers(path: Path) -> dict[str, list[str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        row = next(reader, [])
    headers = [str(cell).strip() for cell in row if normalize_blank(cell) is not None]
    return {"": headers}


def _inspect_excel_headers(path: Path) -> dict[str, list[str]]:
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True, keep_vba=False)
    try:
        headers_by_sheet: dict[str, list[str]] = {}
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            first_row = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), ())
            headers = [str(cell).strip() for cell in first_row if normalize_blank(cell) is not None]
            headers_by_sheet[sheet_name] = headers
        return headers_by_sheet
    finally:
        wb.close()


def _schema_match_score(
    file_kind: str,
    headers_by_sheet: dict[str, list[str]],
    schema: dict[str, Any],
) -> tuple[bool, float, list[str], dict[str, list[str]]]:
    """Return (is_exact_match, overlap_ratio, missing_descriptions, extra_columns_by_sheet)."""
    if file_kind != schema["kind"]:
        return False, 0.0, [], {}

    req_sheets: dict[str, list[str]] = schema["sheets"]
    total_req_headers = sum(len(cols) for cols in req_sheets.values())
    matched_headers = 0
    missing_items: list[str] = []
    extra_cols: dict[str, list[str]] = {}

    for sheet_name, req_cols in req_sheets.items():
        if sheet_name not in headers_by_sheet:
            missing_items.append(f"sheet '{sheet_name}'")
            continue
        present = headers_by_sheet[sheet_name]
        present_set = set(present)
        req_set = set(req_cols)
        matched_headers += len(req_set & present_set)
        missing_cols = [c for c in req_cols if c not in present_set]
        if missing_cols:
            if sheet_name:
                missing_items.extend(f"{sheet_name}:{c}" for c in missing_cols)
            else:
                missing_items.extend(missing_cols)
        extras = [c for c in present if c not in req_set]
        if extras:
            extra_cols[sheet_name] = extras

    ratio = matched_headers / total_req_headers if total_req_headers else 0.0
    is_exact = len(missing_items) == 0
    return is_exact, ratio, missing_items, extra_cols


def _format_required_summary(schema: dict[str, Any]) -> str:
    parts = []
    for sheet_name, cols in schema["sheets"].items():
        if sheet_name:
            parts.append(f"sheet '{sheet_name}' [{', '.join(cols)}]")
        else:
            parts.append(f"headers [{', '.join(cols)}]")
    return "; ".join(parts)


def discover_sources(data_folder: Path) -> DiscoveryResult:
    """Discover and identify all six required input sources by sheets and headers."""
    candidate_files = sorted(
        p
        for p in data_folder.iterdir()
        if p.is_file()
        and not p.name.startswith("~$")
        and not p.name.startswith(".")
        and p.suffix.lower() in SUPPORTED_EXTENSIONS
    )

    inspected: list[tuple[Path, str, dict[str, list[str]]]] = []
    for file_path in candidate_files:
        ext = file_path.suffix.lower()
        file_kind = "csv" if ext == ".csv" else "excel"
        try:
            headers_by_sheet = (
                _inspect_csv_headers(file_path)
                if file_kind == "csv"
                else _inspect_excel_headers(file_path)
            )
        except Exception as exc:
            raise StopError(
                f"STOP: unable to read headers from {file_path.name}: {exc}",
                code="STOP_UNREADABLE_INPUT",
                details={"file": file_path.name},
            ) from exc
        inspected.append((file_path, file_kind, headers_by_sheet))

    exact_matches: dict[str, list[DiscoveredSource]] = {k: [] for k in SOURCE_SCHEMAS}
    matched_paths: set[Path] = set()
    near_matches: list[tuple[float, str, Path, list[str]]] = []

    for file_path, file_kind, headers_by_sheet in inspected:
        matched_any = False
        best_near: tuple[float, str, list[str]] | None = None
        for source_key, schema in SOURCE_SCHEMAS.items():
            is_exact, ratio, missing_items, extra_cols = _schema_match_score(
                file_kind, headers_by_sheet, schema
            )
            if is_exact:
                present_opt = [
                    s for s in schema.get("optional_sheets", []) if s in headers_by_sheet
                ]
                exact_matches[source_key].append(
                    DiscoveredSource(
                        source_key=source_key,
                        path=file_path,
                        kind=file_kind,
                        headers_by_sheet=headers_by_sheet,
                        extra_columns=extra_cols,
                        present_optional_sheets=present_opt,
                    )
                )
                matched_paths.add(file_path)
                matched_any = True
                break
            if ratio >= NEAR_MATCH_THRESHOLD:
                if best_near is None or ratio > best_near[0]:
                    best_near = (ratio, source_key, missing_items)

        if not matched_any and best_near is not None:
            near_matches.append((best_near[0], best_near[1], file_path, best_near[2]))

    # Check duplicate candidates first (STOP).
    for source_key, matches in exact_matches.items():
        if len(matches) >= 2:
            names = [m.path.name for m in matches]
            raise StopError(
                f"STOP: two candidate files for source '{source_key}': {', '.join(names)}. "
                "Keep only one in the data folder.",
                code="STOP_DUPLICATE_SOURCE",
                details={"source": source_key, "files": names},
            )

    # Check near-matches for any unmatched source (STOP naming missing headers).
    near_matches.sort(key=lambda item: item[0], reverse=True)
    for _ratio, source_key, file_path, missing_items in near_matches:
        if not exact_matches[source_key]:
            raise StopError(
                f"STOP: {file_path.name} looks like '{source_key}' but is missing: {', '.join(missing_items)}.",
                code="STOP_INCOMPLETE_SCHEMA",
                details={"source": source_key, "file": file_path.name, "missing": missing_items},
            )

    # Check any remaining missing required source (STOP).
    for source_key, schema in SOURCE_SCHEMAS.items():
        if not exact_matches[source_key]:
            req_desc = _format_required_summary(schema)
            raise StopError(
                f"STOP: no file found for source '{source_key}'. Required: {req_desc}.",
                code="STOP_MISSING_SOURCE",
                details={"source": source_key, "required": req_desc},
            )

    resolved_sources = {k: v[0] for k, v in exact_matches.items()}
    unmatched_files = [p.name for p, _, _ in inspected if p not in matched_paths]

    extra_column_warnings: list[dict[str, Any]] = []
    for source_key, src in resolved_sources.items():
        for sheet_name, cols in src.extra_columns.items():
            extra_column_warnings.append(
                {
                    "code": "SCH-EXTRA",
                    "source": source_key,
                    "file": src.path.name,
                    "sheet": sheet_name,
                    "columns": cols,
                }
            )

    return DiscoveryResult(
        sources=resolved_sources,
        unmatched_files=unmatched_files,
        extra_column_warnings=extra_column_warnings,
    )


def _load_csv_rows(path: Path) -> tuple[list[str], list[dict[str, Any]]]:
    df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    headers = [str(col).strip() for col in df.columns]
    df.columns = headers
    rows: list[dict[str, Any]] = []
    for idx, rec in enumerate(df.to_dict(orient="records"), start=2):
        cleaned = {k: normalize_blank(v) for k, v in rec.items()}
        if all(v is None for v in cleaned.values()):
            continue
        cleaned["_source_row"] = idx
        rows.append(cleaned)
    return headers, rows


def _load_excel_tables(
    path: Path,
    sheet_names: list[str],
) -> tuple[dict[str, list[str]], dict[str, list[dict[str, Any]]]]:
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True, keep_vba=False)
    try:
        headers_by_sheet: dict[str, list[str]] = {}
        tables: dict[str, list[dict[str, Any]]] = {}
        for sheet_name in sheet_names:
            if sheet_name not in wb.sheetnames:
                continue
            ws = wb[sheet_name]
            row_iter = ws.iter_rows(min_row=1, values_only=True)
            header_tuple = next(row_iter, ())
            raw_headers = [
                (col_idx, str(cell).strip())
                for col_idx, cell in enumerate(header_tuple)
                if normalize_blank(cell) is not None
            ]
            headers = [name for _, name in raw_headers]
            headers_by_sheet[sheet_name] = headers
            sheet_rows: list[dict[str, Any]] = []
            for excel_row_num, values in enumerate(row_iter, start=2):
                record: dict[str, Any] = {}
                for col_idx, col_name in raw_headers:
                    val = values[col_idx] if col_idx < len(values) else None
                    record[col_name] = normalize_blank(val)
                if all(v is None for v in record.values()):
                    continue
                record["_source_row"] = excel_row_num
                sheet_rows.append(record)
            tables[sheet_name] = sheet_rows
        return headers_by_sheet, tables
    finally:
        wb.close()


def load_sources(discovery: DiscoveryResult) -> LoadedData:
    """Load all discovered sources into normalized records with source_row and SHA-256 hashes."""
    loaded_sources: dict[str, LoadedSource] = {}
    for source_key, disc in discovery.sources.items():
        schema = SOURCE_SCHEMAS[source_key]
        hash_before = sha256_file(disc.path)
        if disc.kind == "csv":
            headers, rows = _load_csv_rows(disc.path)
            tables = {"": rows}
            headers_by_sheet = {"": headers}
        else:
            target_sheets = list(schema["sheets"].keys()) + list(disc.present_optional_sheets)
            headers_by_sheet, tables = _load_excel_tables(disc.path, target_sheets)

        row_counts = {sheet: len(rows) for sheet, rows in tables.items()}
        loaded_sources[source_key] = LoadedSource(
            source_key=source_key,
            path=disc.path,
            filename=disc.path.name,
            sha256_before=hash_before,
            sha256_after=None,
            tables=tables,
            headers_by_sheet=headers_by_sheet,
            row_counts=row_counts,
        )

    return LoadedData(
        sources=loaded_sources,
        unmatched_files=list(discovery.unmatched_files),
        extra_column_warnings=list(discovery.extra_column_warnings),
    )


def verify_input_hashes(loaded: LoadedData) -> tuple[bool, list[dict[str, str]]]:
    """Compute sha256_after for every input file and confirm none were modified."""
    mismatches: list[dict[str, str]] = []
    for src in loaded.sources.values():
        after = sha256_file(src.path)
        src.sha256_after = after
        if after != src.sha256_before:
            mismatches.append(
                {
                    "source": src.source_key,
                    "file": src.filename,
                    "sha256_before": src.sha256_before,
                    "sha256_after": after,
                }
            )
    return len(mismatches) == 0, mismatches
