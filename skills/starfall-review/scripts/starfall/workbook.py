"""Excel workbook generator with live Excel/Google-Sheets compatible formulas, defined names, and Cross-Check."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.workbook.defined_name import DefinedName

from . import MODEL_VERSION
from .io import LoadedData, parse_date, parse_decimal, parse_percent
from .policies import PolicyConfig
from .rules import ParsedRules

FONT_NAME = "Arial"
FONT_BASE = Font(name=FONT_NAME, size=10, color="000000")
FONT_BOLD = Font(name=FONT_NAME, size=10, bold=True, color="000000")
FONT_TITLE = Font(name=FONT_NAME, size=13, bold=True, color="1F3864")
FONT_SECTION = Font(name=FONT_NAME, size=11, bold=True, color="1F3864")
FONT_HEADER = Font(name=FONT_NAME, size=10, bold=True, color="FFFFFF")
FONT_BLUE = Font(name=FONT_NAME, size=10, color="0000FF")
FONT_GREEN = Font(name=FONT_NAME, size=10, color="008000")
FONT_GRAY = Font(name=FONT_NAME, size=10, color="595959")
FONT_BANNER = Font(name=FONT_NAME, size=10, bold=True, color="9C0006")
FONT_PASS = Font(name=FONT_NAME, size=10, bold=True, color="006100")
FONT_FAIL = Font(name=FONT_NAME, size=10, bold=True, color="9C0006")

FILL_HEADER = PatternFill("solid", fgColor="1F3864")
FILL_SUBHEADER = PatternFill("solid", fgColor="D9E1F2")
FILL_YELLOW = PatternFill("solid", fgColor="FFF2CC")
FILL_BANNER = PatternFill("solid", fgColor="FFC7CE")
FILL_PASS = PatternFill("solid", fgColor="C6EFCE")
FILL_FAIL = PatternFill("solid", fgColor="FFC7CE")
FILL_ZEBRA = PatternFill("solid", fgColor="F7F9FC")

THIN_SIDE = Side(style="thin", color="D9D9D9")
BORDER_CELL = Border(left=THIN_SIDE, right=THIN_SIDE, top=THIN_SIDE, bottom=THIN_SIDE)

FMT_MONEY = "#,##0.00"
FMT_INT = "#,##0"
FMT_PCT = "0.0%"
FMT_RATIO = "0.000"
FMT_DATE = "yyyy-mm-dd"

DRAFT_BANNER_TEXT = "DRAFT — calculations do not imply approval. No amounts are released."


def _to_excel_val(val: Any) -> Any:
    if isinstance(val, Decimal):
        return float(val)
    return val


def _style_header_row(ws, row_idx: int, num_cols: int) -> None:
    for col in range(1, num_cols + 1):
        cell = ws.cell(row=row_idx, column=col)
        cell.font = FONT_HEADER
        cell.fill = FILL_HEADER
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER_CELL
    ws.row_dimensions[row_idx].height = 24


def _apply_table_chrome(ws, header_row: int = 1, last_col: int | None = None, last_row: int | None = None) -> None:
    ws.freeze_panes = f"A{header_row + 1}"
    lc = last_col or ws.max_column
    lr = last_row or ws.max_row
    if lc >= 1 and lr >= header_row:
        ws.auto_filter.ref = f"A{header_row}:{get_column_letter(lc)}{lr}"


def _autosize_columns(ws, min_width: int = 10, max_width: int = 44) -> None:
    for col_idx in range(1, ws.max_column + 1):
        col_letter = get_column_letter(col_idx)
        best = min_width
        for row_idx in range(1, min(ws.max_row, 300) + 1):
            val = ws.cell(row=row_idx, column=col_idx).value
            if val is None:
                continue
            text = str(val)
            if not text:
                continue
            if text.startswith("="):
                length = 14
            else:
                lines = text.splitlines()
                length = min(max_width, (max(len(line) for line in lines) if lines else 0) + 3)
            if length > best:
                best = length
        ws.column_dimensions[col_letter].width = min(max_width, best)


def _add_defined_name(wb: openpyxl.Workbook, name: str, sheet_title: str, ref: str) -> None:
    quoted = f"'{sheet_title}'" if " " in sheet_title else sheet_title
    dn = DefinedName(name=name, attr_text=f"{quoted}!{ref}")
    wb.defined_names.add(dn)


def _find_libreoffice() -> str | None:
    for candidate in ("soffice", "libreoffice"):
        found = shutil.which(candidate)
        if found:
            return found
    for path in (
        Path(r"C:\Program Files\LibreOffice\program\soffice.exe"),
        Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"),
        Path("/Applications/LibreOffice.app/Contents/MacOS/soffice"),
    ):
        if path.is_file():
            return str(path)
    return None


def _write_input_tabs(wb: openpyxl.Workbook, loaded: LoadedData) -> dict[str, dict[str, Any]]:
    """Create IN_* input tabs as blue values with Source Row column. Excludes employee names."""
    meta: dict[str, dict[str, Any]] = {}

    def make_tab(title: str, headers: list[str], rows: list[list[Any]]) -> dict[str, Any]:
        ws = wb.create_sheet(title)
        ws.append(headers)
        _style_header_row(ws, 1, len(headers))
        for r_idx, row_vals in enumerate(rows, start=2):
            for c_idx, val in enumerate(row_vals, start=1):
                cell = ws.cell(row=r_idx, column=c_idx, value=_to_excel_val(val))
                cell.font = FONT_BLUE
                cell.border = BORDER_CELL
                if isinstance(val, date):
                    cell.number_format = FMT_DATE
        _apply_table_chrome(ws, 1, len(headers), max(2, len(rows) + 1))
        _autosize_columns(ws)
        col_map = {h: get_column_letter(i) for i, h in enumerate(headers, start=1)}
        return {"last_row": len(rows) + 1, "cols": col_map}

    # IN_Roster (EXPLICITLY omits Fictional Employee Name — A16)
    roster_src = loaded.sources["roster"]
    roster_headers = [
        "Source Row",
        "Row Key",
        "Employee ID",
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
    roster_out = []
    for r in roster_src.tables[""]:
        hd, _ = parse_date(r.get("Hire Date"))
        td, _ = parse_date(r.get("Termination Date"))
        fte, _ = parse_decimal(r.get("FTE"))
        bp, _ = parse_decimal(r.get("Base Pay"))
        ovr, _ = parse_percent(r.get("Bonus Target Override"))
        roster_out.append(
            [
                r["_source_row"],
                f"R{r['_source_row']}",
                r.get("Employee ID"),
                r.get("Country"),
                r.get("City"),
                r.get("Game Team"),
                r.get("Job Family"),
                r.get("Compensation Level"),
                r.get("Role Type"),
                hd if hd is not None else r.get("Hire Date"),
                td if td is not None else r.get("Termination Date"),
                r.get("Worker Status"),
                fte if fte is not None else r.get("FTE"),
                r.get("Pay Frequency"),
                bp if bp is not None else r.get("Base Pay"),
                r.get("Currency"),
                r.get("Bonus Plan"),
                ovr if ovr is not None else r.get("Bonus Target Override"),
            ]
        )
    meta["IN_Roster"] = make_tab("IN_Roster", roster_headers, roster_out)

    # IN_Market
    mkt_headers = [
        "Source Row",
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
    mkt_out = []
    for r in loaded.sources["market"].tables["Market Reference"]:
        pvals = [parse_decimal(r.get(c))[0] for c in ("P25", "P50", "P60", "P75", "P90")]
        ss, _ = parse_decimal(r.get("Sample Size"))
        ed, _ = parse_date(r.get("Effective Date"))
        mkt_out.append(
            [
                r["_source_row"],
                r.get("Market"),
                r.get("Job Family"),
                r.get("Level"),
                *pvals,
                int(ss) if ss is not None else r.get("Sample Size"),
                r.get("Data Confidence"),
                r.get("Currency"),
                ed if ed is not None else r.get("Effective Date"),
            ]
        )
    meta["IN_Market"] = make_tab("IN_Market", mkt_headers, mkt_out)

    # IN_Factors (includes TypeKey helper column for exact INDEX/MATCH)
    fac_headers = [
        "Source Row",
        "TypeKey",
        "Factor Type",
        "Key",
        "Factor",
        "Effective Date",
        "Result Version",
        "Approval Status",
    ]
    fac_out = []
    for r in loaded.sources["incentives"].tables["Annual Bonus Factors"]:
        fv, _ = parse_decimal(r.get("Factor"))
        ed, _ = parse_date(r.get("Effective Date"))
        ft = r.get("Factor Type") or ""
        ky = r.get("Key") or ""
        fac_out.append(
            [
                r["_source_row"],
                f"{ft}|{ky}",
                ft,
                ky,
                fv if fv is not None else r.get("Factor"),
                ed if ed is not None else r.get("Effective Date"),
                r.get("Result Version"),
                r.get("Approval Status"),
            ]
        )
    meta["IN_Factors"] = make_tab("IN_Factors", fac_headers, fac_out)

    # IN_Milestones (includes TeamMsKey helper column)
    ms_headers = [
        "Source Row",
        "TeamMsKey",
        "Game Team",
        "Milestone",
        "Weight",
        "Measurement Date",
        "Achievement Multiplier",
        "Approval Status",
        "Result Version",
    ]
    ms_out = []
    for r in loaded.sources["incentives"].tables["Game Milestones"]:
        wt, _ = parse_percent(r.get("Weight"))
        md, _ = parse_date(r.get("Measurement Date"))
        mu, _ = parse_decimal(r.get("Achievement Multiplier"))
        gt = r.get("Game Team") or ""
        mn = r.get("Milestone") or ""
        ms_out.append(
            [
                r["_source_row"],
                f"{gt}|{mn}",
                gt,
                mn,
                wt if wt is not None else r.get("Weight"),
                md if md is not None else r.get("Measurement Date"),
                mu if mu is not None else r.get("Achievement Multiplier"),
                r.get("Approval Status"),
                r.get("Result Version"),
            ]
        )
    meta["IN_Milestones"] = make_tab("IN_Milestones", ms_headers, ms_out)

    # IN_PlanRules
    pr_headers = ["Source Row", "Rule", "Value", "Units", "Notes"]
    pr_out = [
        [r["_source_row"], r.get("Rule"), r.get("Value"), r.get("Units"), r.get("Notes")]
        for r in loaded.sources["incentives"].tables["Plan Rules"]
    ]
    meta["IN_PlanRules"] = make_tab("IN_PlanRules", pr_headers, pr_out)

    # IN_Payroll (includes MapKey helper column)
    pay_headers = [
        "Source Row",
        "MapKey",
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
    pay_out = []
    for r in loaded.sources["payroll"].tables["Payroll Mapping"]:
        cd, _ = parse_date(r.get("Cutoff Date"))
        pd_dt, _ = parse_date(r.get("Payment Date"))
        mk = f"{r.get('Country') or ''}|{r.get('Worker Type') or ''}|{r.get('Pay Frequency') or ''}|{r.get('Payment Code') or ''}"
        pay_out.append(
            [
                r["_source_row"],
                mk,
                r.get("Country"),
                r.get("Worker Type"),
                r.get("Pay Frequency"),
                r.get("Payroll Period"),
                cd if cd is not None else r.get("Cutoff Date"),
                pd_dt if pd_dt is not None else r.get("Payment Date"),
                r.get("Payment Currency"),
                r.get("Payment Code"),
                r.get("Required Approval"),
                r.get("File Status Field"),
            ]
        )
    meta["IN_Payroll"] = make_tab("IN_Payroll", pay_headers, pay_out)

    # IN_Equity
    eq_headers = [
        "Source Row",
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
    eq_out = []
    for r in loaded.sources["equity"].tables[""]:
        gd, _ = parse_date(r.get("Grant Date"))
        vd, _ = parse_date(r.get("Vesting Date"))
        un, _ = parse_decimal(r.get("Units"))
        uv, _ = parse_decimal(r.get("Fictional Unit Value"))
        cd, _ = parse_date(r.get("Cancellation Date"))
        eq_out.append(
            [
                r["_source_row"],
                r.get("Employee ID"),
                r.get("Grant ID"),
                gd if gd is not None else r.get("Grant Date"),
                vd if vd is not None else r.get("Vesting Date"),
                un if un is not None else r.get("Units"),
                uv if uv is not None else r.get("Fictional Unit Value"),
                r.get("Vesting Status"),
                cd if cd is not None else r.get("Cancellation Date"),
                r.get("Reporting Currency"),
            ]
        )
    meta["IN_Equity"] = make_tab("IN_Equity", eq_headers, eq_out)

    # IN_CEO, IN_Finance, IN_Dictionary (+ optional IN_AIControls)
    ctrl = loaded.sources["controls"].tables
    meta["IN_CEO"] = make_tab(
        "IN_CEO",
        ["Source Row", "Direction", "Requirement", "Application Note"],
        [[r["_source_row"], r.get("Direction"), r.get("Requirement"), r.get("Application Note")] for r in ctrl["CEO Direction"]],
    )
    meta["IN_Finance"] = make_tab(
        "IN_Finance",
        ["Source Row", "Input Type", "Scope", "Value", "Notes"],
        [[r["_source_row"], r.get("Input Type"), r.get("Scope"), r.get("Value"), r.get("Notes")] for r in ctrl["Finance Guardrails"]],
    )
    meta["IN_Dictionary"] = make_tab(
        "IN_Dictionary",
        ["Source Row", "Field", "Source", "Definition", "Type / Currency", "Control Note"],
        [
            [r["_source_row"], r.get("Field"), r.get("Source"), r.get("Definition"), r.get("Type / Currency"), r.get("Control Note")]
            for r in ctrl["Data Dictionary"]
        ],
    )
    if "AI Controls" in ctrl and ctrl["AI Controls"]:
        ai_hdrs = [h for h in loaded.sources["controls"].headers_by_sheet.get("AI Controls", [])]
        meta["IN_AIControls"] = make_tab(
            "IN_AIControls",
            ["Source Row", *ai_hdrs],
            [[r["_source_row"], *[r.get(h) for h in ai_hdrs]] for r in ctrl["AI Controls"]],
        )

    return meta


def _write_assumptions_tab(
    wb: openpyxl.Workbook,
    ws,
    rules: ParsedRules,
    policies: PolicyConfig,
    controls: dict[str, Any],
) -> dict[str, str]:
    """Build Assumptions tab with parameter registry, origin tags, lookup tables, and defined names."""
    headers = ["Parameter", "Value", "Origin", "Source Reference", "Owner", "Decision ID", "Notes"]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))

    scalar_rows = [
        ("PLAN_START", rules.plan_year_start, "SCOPELY_DEFINED", "Plan Rules › Plan Year Start", "PEOPLE_FINANCE", "", "Start of plan year"),
        ("PLAN_END", rules.plan_year_end, "SCOPELY_DEFINED", "Plan Rules › Plan Year End", "PEOPLE_FINANCE", "", "End of plan year"),
        ("REPORTING_CCY", rules.reporting_currency, "SCOPELY_DEFINED", "CEO Direction › Reporting Currency", "FINANCE", "", "Reporting currency"),
        ("W_COMPANY", rules.bonus_weight_company, "SCOPELY_DEFINED", "Plan Rules › Annual Bonus Company Weight", "PEOPLE_FINANCE", "", "Company bonus weight"),
        ("W_TEAM", rules.bonus_weight_team, "SCOPELY_DEFINED", "Plan Rules › Annual Bonus Game-Team Weight", "PEOPLE_FINANCE", "", "Game-team bonus weight"),
        ("W_INDIVIDUAL", rules.bonus_weight_individual, "SCOPELY_DEFINED", "Plan Rules › Annual Bonus Individual Weight", "PEOPLE_FINANCE", "", "Individual bonus weight"),
        ("FACTOR_MIN", rules.bonus_min_factor, "SCOPELY_DEFINED", "Plan Rules › Annual Bonus Minimum Factor", "PEOPLE_FINANCE", "", "Minimum payout factor"),
        ("FACTOR_MAX", rules.bonus_max_factor, "SCOPELY_DEFINED", "Plan Rules › Annual Bonus Maximum Factor", "PEOPLE_FINANCE", "", "Maximum payout factor"),
        ("MS_CAP", rules.milestone_max_achievement, "SCOPELY_DEFINED", "Plan Rules › Milestone Maximum Achievement", "GAME", "", "Milestone achievement cap"),
        ("MS_SERVICE_DAYS", rules.milestone_service_days, "SCOPELY_DEFINED", "Plan Rules › Milestone Service Requirement", "PEOPLE_FINANCE", "", "Minimum days of service"),
        ("MS_ACTIVE_REQ", "Yes" if rules.milestone_active_required else "No", "SCOPELY_DEFINED", "Plan Rules › Milestone Active Employment Requirement", "PEOPLE_FINANCE", "", "Active employment required on measurement date"),
        ("APPROVED_STATUS", rules.bonus_approval_status, "SCOPELY_DEFINED", "Plan Rules › Annual Bonus Approval Status", "PEOPLE_FINANCE", "", "Status required before payroll release"),
        ("GUARDRAIL_MIN_PCT", rules.guardrail_min_pct, "SCOPELY_DEFINED", "CEO Direction › Minimum Guardrail", "COMP", "", "Lower range guardrail percentile"),
        ("GUARDRAIL_MAX_PCT", rules.guardrail_max_pct, "SCOPELY_DEFINED", "CEO Direction › Maximum Guardrail", "COMP", "", "Upper range guardrail percentile"),
        ("SCENARIO_CUT", rules.scenario_cut, "SCOPELY_DEFINED", "Finance Guardrails › Scenario", "FINANCE", "", rules.scenario_label),
        ("TOLERANCE_USD", rules.tolerance_usd, "SCOPELY_DEFINED", "Finance Guardrails › Tolerance", "FINANCE", "", "Maximum unexplained difference"),
        ("WORKER_TYPE_DEFAULT", controls["worker_type_default"], "CANDIDATE_ASSUMPTION", "config/controls.yaml › worker_type_default", "PAYROLL", "D-08", "Assumption A9"),
        ("POLICY_P1", policies.get("P1_leaver_eligibility"), "CANDIDATE_POLICY", "config/policies.yaml › P1_leaver_eligibility", "PEOPLE_FINANCE", "D-01", "Leaver eligibility"),
        ("POLICY_P2", policies.get("P2_proration_method"), "CANDIDATE_POLICY", "config/policies.yaml › P2_proration_method", "PEOPLE_FINANCE", "D-02", "Proration method"),
        ("POLICY_P3", policies.get("P3_pending_in_forecast"), "CANDIDATE_POLICY", "config/policies.yaml › P3_pending_in_forecast", "FINANCE", "D-03", "Pending milestones in forecast"),
        ("POLICY_P4", policies.get("P4_range_guardrail"), "CANDIDATE_POLICY", "config/policies.yaml › P4_range_guardrail", "COMP", "D-04", "Range guardrail enforcement"),
        ("POLICY_P6", policies.get("P6_equity_annualization"), "CANDIDATE_POLICY", "config/policies.yaml › P6_equity_annualization", "COMP", "D-05", "Equity annualization basis"),
        ("SAFETY_VALIDATOR", "ENFORCED", "SAFETY_CONTROL", "Non-configurable (V1-V11)", "COMP", "D-13", "One-pass mechanical validator"),
        ("HUMAN_GATE_RANGES", "Compensation Leader", "SCOPELY_HUMAN_GATE", "AI Controls › Range publication", "COMP", "", "Required before publication"),
        ("HUMAN_GATE_INCENTIVES", "People and Finance", "SCOPELY_HUMAN_GATE", "AI Controls › Incentive approval", "PEOPLE_FINANCE", "", "Required before commitment"),
        ("HUMAN_GATE_PAYROLL", "Payroll Owner", "SCOPELY_HUMAN_GATE", "AI Controls › Payroll release", "PAYROLL", "", "Required before submission"),
    ]

    # Add FX scalar defined names dynamically for every currency in rules.fx_per_reporting
    for ccy, rate in sorted(rules.fx_per_reporting.items()):
        scalar_rows.append(
            (f"FX_{ccy}", rate, "SCOPELY_DEFINED", f"Finance Guardrails › FX Rate ({ccy})", "FINANCE", "", f"Units of {ccy} per 1 {rules.reporting_currency}")
        )

    row_cursor = 2
    for name, val, origin, sref, owner, did, note in scalar_rows:
        ws.cell(row=row_cursor, column=1, value=name).font = FONT_BOLD
        c_val = ws.cell(row=row_cursor, column=2, value=_to_excel_val(val))
        c_val.font = FONT_BLUE
        if isinstance(val, date):
            c_val.number_format = FMT_DATE
        ws.cell(row=row_cursor, column=3, value=origin).font = FONT_BASE
        ws.cell(row=row_cursor, column=4, value=sref).font = FONT_BASE
        ws.cell(row=row_cursor, column=5, value=owner).font = FONT_BASE
        ws.cell(row=row_cursor, column=6, value=did).font = FONT_BASE
        ws.cell(row=row_cursor, column=7, value=note).font = FONT_BASE
        for c in range(1, 8):
            ws.cell(row=row_cursor, column=c).border = BORDER_CELL
        _add_defined_name(wb, name, "Assumptions", f"$B${row_cursor}")
        row_cursor += 1

    # Structured lookup tables in columns I..T (each cleanly named via Defined Names)
    lookup_refs: dict[str, str] = {}

    def write_lookup_table(start_row: int, title: str, hdrs: list[str], data: list[list[Any]], col_names: list[str]) -> int:
        ws.cell(row=start_row, column=9, value=title).font = FONT_SECTION
        hdr_row = start_row + 1
        for i, h in enumerate(hdrs):
            c = ws.cell(row=hdr_row, column=9 + i, value=h)
            c.font = FONT_HEADER
            c.fill = FILL_HEADER
            c.border = BORDER_CELL
        first_data = hdr_row + 1
        for r_off, row_vals in enumerate(data):
            r_num = first_data + r_off
            for i, v in enumerate(row_vals):
                c = ws.cell(row=r_num, column=9 + i, value=_to_excel_val(v))
                c.font = FONT_BLUE
                c.border = BORDER_CELL
        last_data = max(first_data, first_data + len(data) - 1)
        for i, dn in enumerate(col_names):
            col_ltr = get_column_letter(9 + i)
            rng_ref = f"${col_ltr}${first_data}:${col_ltr}${last_data}"
            _add_defined_name(wb, dn, "Assumptions", rng_ref)
            lookup_refs[dn] = f"Assumptions!{rng_ref}"
        return last_data + 2

    t_row = 1
    t_row = write_lookup_table(
        t_row,
        "Market Mapping (A1)",
        ["Country|City", "Market", "Market Currency"],
        [[f"{m['country']}|{m['city']}", m["market"], m["currency"]] for m in controls["market_mapping"]],
        ["MapKey", "MapMarket", "MapCcy"],
    )
    t_row = write_lookup_table(
        t_row,
        "FX Rates",
        ["Currency", "Rate per Reporting"],
        [[ccy, rate] for ccy, rate in sorted(rules.fx_per_reporting.items())],
        ["FxCcy", "FxRate"],
    )
    t_row = write_lookup_table(
        t_row,
        "Rounding Increments",
        ["Currency", "Increment"],
        [[ccy, inc] for ccy, inc in sorted(rules.rounding_increment.items())],
        ["RoundCcy", "RoundInc"],
    )
    t_row = write_lookup_table(
        t_row,
        "Midpoint Percentiles",
        ["Job Family", "Midpoint Pct"],
        [[fam, pct] for fam, pct in sorted(rules.midpoint_pct.items())],
        ["MidpointFamily", "MidpointPct"],
    )
    t_row = write_lookup_table(
        t_row,
        "Range Factors",
        ["Level", "Min Factor", "Mid Factor", "Max Factor"],
        [[lvl, f[0], f[1], f[2]] for lvl, f in sorted(rules.range_factors.items())],
        ["FactorLevel", "FactorMin", "FactorMid", "FactorMax"],
    )
    t_row = write_lookup_table(
        t_row,
        "Annual Bonus Targets",
        ["Level", "Target %"],
        [[lvl, pct] for lvl, pct in sorted(rules.bonus_target_by_level.items())],
        ["BonusLevel", "BonusTarget"],
    )
    t_row = write_lookup_table(
        t_row,
        "Milestone Targets",
        ["Level", "Milestone %"],
        [[lvl, pct] for lvl, pct in sorted(rules.milestone_target_by_level.items())],
        ["MsLevel", "MsTarget"],
    )
    write_lookup_table(
        t_row,
        "Milestone Weights",
        ["Milestone", "Weight"],
        [[name, wt] for name, wt in sorted(rules.milestone_name_to_weight.items())],
        ["MsName", "MsWeight"],
    )

    ws.freeze_panes = "A2"
    _autosize_columns(ws)
    return lookup_refs


def _write_salary_ranges_tab(ws, in_mkt: dict[str, Any], ranges: list[dict[str, Any]]) -> dict[str, Any]:
    headers = [
        "Market", "Job Family", "Level",
        "P25", "P50", "P60", "P75", "P90",
        "Currency", "Data Confidence", "Range Key",
        "Midpoint Pct", "Raw Midpoint", "Rounding", "Midpoint",
        "Min Factor", "Max Factor", "Formula Min", "Formula Max",
        "Final Min", "Final Max", "Guardrail Note", "Spread", "Percentile Order OK",
        "Approved By", "Approval Date",
    ]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))
    cols = {h: get_column_letter(i) for i, h in enumerate(headers, start=1)}

    m_cols = in_mkt["cols"]
    for idx, _sr in enumerate(ranges, start=2):
        # Links to IN_Market (green)
        ws.cell(idx, 1, f"=IN_Market!{m_cols['Market']}{idx}").font = FONT_GREEN
        ws.cell(idx, 2, f"=IN_Market!{m_cols['Job Family']}{idx}").font = FONT_GREEN
        ws.cell(idx, 3, f"=IN_Market!{m_cols['Level']}{idx}").font = FONT_GREEN
        for p_i, p_col in enumerate(("P25", "P50", "P60", "P75", "P90"), start=4):
            c = ws.cell(idx, p_i, f"=IN_Market!{m_cols[p_col]}{idx}")
            c.font = FONT_GREEN
            c.number_format = FMT_INT
        ws.cell(idx, 9, f"=IN_Market!{m_cols['Currency']}{idx}").font = FONT_GREEN
        ws.cell(idx, 10, f"=IN_Market!{m_cols['Data Confidence']}{idx}").font = FONT_GREEN

        # Formulas (black / green)
        ws.cell(idx, 11, f'=A{idx}&"|"&B{idx}&"|"&C{idx}').font = FONT_BASE
        ws.cell(idx, 12, f"=IFERROR(INDEX(MidpointPct, MATCH(B{idx}, MidpointFamily, 0)), \"\")").font = FONT_GREEN
        c_raw = ws.cell(idx, 13, f"=IF(L{idx}=\"\", \"\", INDEX(D{idx}:H{idx}, MATCH(L{idx}, $D$1:$H$1, 0)))")
        c_raw.font = FONT_BASE
        c_raw.number_format = FMT_INT
        c_inc = ws.cell(idx, 14, f"=IFERROR(INDEX(RoundInc, MATCH(I{idx}, RoundCcy, 0)), \"\")")
        c_inc.font = FONT_GREEN
        c_inc.number_format = FMT_INT
        c_mid = ws.cell(idx, 15, f"=IF(OR(M{idx}=\"\", N{idx}=\"\"), \"\", ROUND(M{idx}/N{idx}, 0)*N{idx})")
        c_mid.font = FONT_BASE
        c_mid.number_format = FMT_INT
        c_fmin = ws.cell(idx, 16, f"=IFERROR(INDEX(FactorMin, MATCH(C{idx}, FactorLevel, 0)), \"\")")
        c_fmin.font = FONT_GREEN
        c_fmin.number_format = FMT_PCT
        c_fmax = ws.cell(idx, 17, f"=IFERROR(INDEX(FactorMax, MATCH(C{idx}, FactorLevel, 0)), \"\")")
        c_fmax.font = FONT_GREEN
        c_fmax.number_format = FMT_PCT
        c_form_min = ws.cell(idx, 18, f"=IF(OR(O{idx}=\"\", P{idx}=\"\"), \"\", O{idx}*P{idx})")
        c_form_min.font = FONT_BASE
        c_form_min.number_format = FMT_INT
        c_form_max = ws.cell(idx, 19, f"=IF(OR(O{idx}=\"\", Q{idx}=\"\"), \"\", O{idx}*Q{idx})")
        c_form_max.font = FONT_BASE
        c_form_max.number_format = FMT_INT

        floor_expr = f"INDEX(D{idx}:H{idx}, MATCH(GUARDRAIL_MIN_PCT, $D$1:$H$1, 0))"
        ceil_expr = f"INDEX(D{idx}:H{idx}, MATCH(GUARDRAIL_MAX_PCT, $D$1:$H$1, 0))"
        c_fin_min = ws.cell(idx, 20, f'=IF(R{idx}="", "", IF(POLICY_P4="CLAMP", MAX(R{idx}, {floor_expr}), R{idx}))')
        c_fin_min.font = FONT_BASE
        c_fin_min.number_format = FMT_INT
        c_fin_max = ws.cell(idx, 21, f'=IF(S{idx}="", "", IF(POLICY_P4="CLAMP", MIN(S{idx}, {ceil_expr}), S{idx}))')
        c_fin_max.font = FONT_BASE
        c_fin_max.number_format = FMT_INT
        ws.cell(
            idx,
            22,
            f'=IF(R{idx}="", "", IF(R{idx}<{floor_expr}, "Min raised to "&GUARDRAIL_MIN_PCT, "")&IF(S{idx}>{ceil_expr}, IF(R{idx}<{floor_expr}, "; ", "")&"Max capped at "&GUARDRAIL_MAX_PCT, ""))',
        ).font = FONT_BASE
        c_sp = ws.cell(idx, 23, f'=IF(OR(T{idx}="", U{idx}="", T{idx}=0), "", (U{idx}-T{idx})/T{idx})')
        c_sp.font = FONT_BASE
        c_sp.number_format = FMT_PCT
        ws.cell(idx, 24, f"=AND(D{idx}<=E{idx}, E{idx}<=F{idx}, F{idx}<=G{idx}, G{idx}<=H{idx})").font = FONT_BASE

        for sign_col in (25, 26):
            sc = ws.cell(idx, sign_col, "")
            sc.fill = FILL_YELLOW
            sc.font = FONT_BASE
        for c_i in range(1, len(headers) + 1):
            ws.cell(idx, c_i).border = BORDER_CELL

    last_row = len(ranges) + 1
    _apply_table_chrome(ws, 1, len(headers), max(2, last_row))
    _autosize_columns(ws)
    return {"cols": cols, "last_row": last_row}


def _write_milestone_detail_tab(
    ws,
    in_roster: dict[str, Any],
    in_ms: dict[str, Any],
    milestone_lines: list[dict[str, Any]],
) -> dict[str, Any]:
    headers = [
        "Row Key", "Employee ID", "Game Team", "Milestone",
        "Base Pay (Local)", "Level", "Hire Date", "Termination Date",
        "Milestone %", "Weight", "Measurement Date", "Multiplier",
        "Approval Status", "Capped Multiplier", "Service Days", "Active on Date",
        "Eligible", "Counted", "Target (Local)", "Forecast (Local)", "Provisional",
    ]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))
    cols = {h: get_column_letter(i) for i, h in enumerate(headers, start=1)}

    r_last = in_roster["last_row"]
    m_last = in_ms["last_row"]
    rc = in_roster["cols"]
    mc = in_ms["cols"]

    for idx, ml in enumerate(milestone_lines, start=2):
        ws.cell(idx, 1, ml["row_key"]).font = FONT_GRAY
        ws.cell(idx, 2, f"=INDEX(IN_Roster!${rc['Employee ID']}$2:${rc['Employee ID']}${r_last}, MATCH(A{idx}, IN_Roster!${rc['Row Key']}$2:${rc['Row Key']}${r_last}, 0))").font = FONT_GREEN
        ws.cell(idx, 3, f"=INDEX(IN_Roster!${rc['Game Team']}$2:${rc['Game Team']}${r_last}, MATCH(A{idx}, IN_Roster!${rc['Row Key']}$2:${rc['Row Key']}${r_last}, 0))").font = FONT_GREEN
        ws.cell(idx, 4, ml["milestone"]).font = FONT_GRAY

        c_base = ws.cell(idx, 5, f"=INDEX(IN_Roster!${rc['Base Pay']}$2:${rc['Base Pay']}${r_last}, MATCH(A{idx}, IN_Roster!${rc['Row Key']}$2:${rc['Row Key']}${r_last}, 0))")
        c_base.font = FONT_GREEN
        c_base.number_format = FMT_MONEY
        ws.cell(idx, 6, f"=INDEX(IN_Roster!${rc['Compensation Level']}$2:${rc['Compensation Level']}${r_last}, MATCH(A{idx}, IN_Roster!${rc['Row Key']}$2:${rc['Row Key']}${r_last}, 0))").font = FONT_GREEN
        c_hd = ws.cell(idx, 7, f"=INDEX(IN_Roster!${rc['Hire Date']}$2:${rc['Hire Date']}${r_last}, MATCH(A{idx}, IN_Roster!${rc['Row Key']}$2:${rc['Row Key']}${r_last}, 0))")
        c_hd.font = FONT_GREEN
        c_hd.number_format = FMT_DATE
        c_td = ws.cell(idx, 8, f'=IF(INDEX(IN_Roster!${rc["Termination Date"]}$2:${rc["Termination Date"]}${r_last}, MATCH(A{idx}, IN_Roster!${rc["Row Key"]}$2:${rc["Row Key"]}${r_last}, 0))="", "", INDEX(IN_Roster!${rc["Termination Date"]}$2:${rc["Termination Date"]}${r_last}, MATCH(A{idx}, IN_Roster!${rc["Row Key"]}$2:${rc["Row Key"]}${r_last}, 0)))')
        c_td.font = FONT_GREEN
        c_td.number_format = FMT_DATE

        c_mp = ws.cell(idx, 9, f'=IF(F{idx}="", "", IFERROR(INDEX(MsTarget, MATCH(F{idx}, MsLevel, 0)), ""))')
        c_mp.font = FONT_GREEN
        c_mp.number_format = FMT_PCT
        c_wt = ws.cell(idx, 10, f'=IFERROR(INDEX(MsWeight, MATCH(D{idx}, MsName, 0)), "")')
        c_wt.font = FONT_GREEN
        c_wt.number_format = FMT_PCT

        c_md = ws.cell(idx, 11, f'=INDEX(IN_Milestones!${mc["Measurement Date"]}$2:${mc["Measurement Date"]}${m_last}, MATCH(C{idx}&"|"&D{idx}, IN_Milestones!${mc["TeamMsKey"]}$2:${mc["TeamMsKey"]}${m_last}, 0))')
        c_md.font = FONT_GREEN
        c_md.number_format = FMT_DATE
        c_mu = ws.cell(idx, 12, f'=INDEX(IN_Milestones!${mc["Achievement Multiplier"]}$2:${mc["Achievement Multiplier"]}${m_last}, MATCH(C{idx}&"|"&D{idx}, IN_Milestones!${mc["TeamMsKey"]}$2:${mc["TeamMsKey"]}${m_last}, 0))')
        c_mu.font = FONT_GREEN
        c_mu.number_format = FMT_RATIO
        ws.cell(idx, 13, f'=INDEX(IN_Milestones!${mc["Approval Status"]}$2:${mc["Approval Status"]}${m_last}, MATCH(C{idx}&"|"&D{idx}, IN_Milestones!${mc["TeamMsKey"]}$2:${mc["TeamMsKey"]}${m_last}, 0))').font = FONT_GREEN

        c_cap = ws.cell(idx, 14, f"=MIN(L{idx}, MS_CAP)")
        c_cap.font = FONT_BASE
        c_cap.number_format = FMT_RATIO
        ws.cell(idx, 15, f'=IF(OR(K{idx}="", G{idx}=""), "", K{idx}-G{idx})').font = FONT_BASE
        ws.cell(idx, 16, f'=IF(OR(K{idx}="", G{idx}=""), FALSE, AND(G{idx}<=K{idx}, OR(H{idx}="", H{idx}>=K{idx})))').font = FONT_BASE
        ws.cell(idx, 17, f'=IF(O{idx}="", FALSE, AND(O{idx}>=MS_SERVICE_DAYS, OR(P{idx}, MS_ACTIVE_REQ="No")))').font = FONT_BASE
        ws.cell(idx, 18, f'=IF(M{idx}=APPROVED_STATUS, 1, IF(AND(M{idx}="Pending", POLICY_P3="INCLUDE_PROVISIONAL"), 1, 0))').font = FONT_BASE

        c_tgt = ws.cell(idx, 19, f'=IF(AND(Q{idx}, I{idx}<>"", E{idx}<>""), E{idx}*I{idx}*J{idx}, 0)')
        c_tgt.font = FONT_BASE
        c_tgt.number_format = FMT_MONEY
        c_fcst = ws.cell(idx, 20, f'=IF(AND(Q{idx}, R{idx}=1, I{idx}<>"", E{idx}<>""), IF(AND(POLICY_P1="FORFEIT", H{idx}<>"", H{idx}<=PLAN_END), 0, S{idx}*N{idx}), 0)')
        c_fcst.font = FONT_BASE
        c_fcst.number_format = FMT_MONEY
        ws.cell(idx, 21, f"=AND(M{idx}<>APPROVED_STATUS, R{idx}=1)").font = FONT_BASE

        for c_i in range(1, len(headers) + 1):
            ws.cell(idx, c_i).border = BORDER_CELL

    last_row = len(milestone_lines) + 1
    _apply_table_chrome(ws, 1, len(headers), max(2, last_row))
    _autosize_columns(ws)
    return {"cols": cols, "last_row": last_row}


def _write_equity_detail_tab(ws, in_eq: dict[str, Any], equity_rows: list[dict[str, Any]], p6: str) -> dict[str, Any]:
    headers = [
        "Source Row", "Employee ID", "Grant ID", "Grant Date", "Vesting Date",
        "Units", "Unit Value (USD)", "Vesting Status", "Cancellation Date", "Reporting Currency",
        "Value (USD)", "Include", "Reason", "Attributed Row", "Annualized (USD)",
    ]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))
    cols = {h: get_column_letter(i) for i, h in enumerate(headers, start=1)}
    ec = in_eq["cols"]

    for idx, eq in enumerate(equity_rows, start=2):
        ws.cell(idx, 1, f"=IN_Equity!{ec['Source Row']}{idx}").font = FONT_GREEN
        ws.cell(idx, 2, f"=IN_Equity!{ec['Employee ID']}{idx}").font = FONT_GREEN
        ws.cell(idx, 3, f"=IN_Equity!{ec['Grant ID']}{idx}").font = FONT_GREEN
        c_gd = ws.cell(idx, 4, f"=IN_Equity!{ec['Grant Date']}{idx}")
        c_gd.font = FONT_GREEN
        c_gd.number_format = FMT_DATE
        c_vd = ws.cell(idx, 5, f"=IN_Equity!{ec['Vesting Date']}{idx}")
        c_vd.font = FONT_GREEN
        c_vd.number_format = FMT_DATE
        c_un = ws.cell(idx, 6, f"=IN_Equity!{ec['Units']}{idx}")
        c_un.font = FONT_GREEN
        c_un.number_format = FMT_INT
        c_uv = ws.cell(idx, 7, f"=IN_Equity!{ec['Fictional Unit Value']}{idx}")
        c_uv.font = FONT_GREEN
        c_uv.number_format = FMT_MONEY
        ws.cell(idx, 8, f"=IN_Equity!{ec['Vesting Status']}{idx}").font = FONT_GREEN
        c_cd = ws.cell(idx, 9, f'=IF(IN_Equity!{ec["Cancellation Date"]}{idx}="", "", IN_Equity!{ec["Cancellation Date"]}{idx})')
        c_cd.font = FONT_GREEN
        c_cd.number_format = FMT_DATE
        ws.cell(idx, 10, f"=IN_Equity!{ec['Reporting Currency']}{idx}").font = FONT_GREEN

        c_val = ws.cell(idx, 11, f'=IF(OR(F{idx}="", G{idx}=""), 0, F{idx}*G{idx})')
        c_val.font = FONT_BASE
        c_val.number_format = FMT_MONEY

        ws.cell(idx, 12, "Yes" if eq["include"] else "No").font = FONT_GRAY
        ws.cell(idx, 13, eq["reason"]).font = FONT_GRAY
        ws.cell(idx, 14, eq["attributed_row_key"] or "").font = FONT_GRAY

        if p6 == "PLAN_YEAR_VESTING":
            c_ann = ws.cell(idx, 15, f'=IF(AND(L{idx}="Yes", YEAR(E{idx})=YEAR(PLAN_START)), K{idx}, 0)')
            c_ann.font = FONT_BASE
        else:
            c_ann = ws.cell(idx, 15, _to_excel_val(eq["annualized_usd"]))
            c_ann.font = FONT_GRAY
        c_ann.number_format = FMT_MONEY

        for c_i in range(1, len(headers) + 1):
            ws.cell(idx, c_i).border = BORDER_CELL

    last_row = len(equity_rows) + 1
    _apply_table_chrome(ws, 1, len(headers), max(2, last_row))
    _autosize_columns(ws)
    return {"cols": cols, "last_row": last_row}


def _write_employee_calc_tab(
    ws,
    in_roster: dict[str, Any],
    in_fac: dict[str, Any],
    sr_meta: dict[str, Any],
    ms_meta: dict[str, Any],
    eq_meta: dict[str, Any],
    employees: list[dict[str, Any]],
    p2: str,
) -> dict[str, Any]:
    headers = [
        "Row Key", "Employee ID", "Country", "City", "Game Team", "Job Family", "Level",
        "Hire Date", "Termination Date", "Worker Status", "Pay Currency", "Base Pay (Local)", "Override",
        "Market", "Market Currency", "Range Key", "Range Min", "Range Mid", "Range Max",
        "Compa-ratio", "Penetration", "Range Status", "FX Rate", "Base Pay (USD)",
        "Eligible Start", "Eligible End", "Proration", "Bonus Target %",
        "Company Factor", "Team Factor", "Individual Factor", "Payout Factor",
        "Target Bonus (Local)", "Forecast Bonus (Local)", "Target Milestone (Local)", "Forecast Milestone (Local)",
        "Target Bonus (USD)", "Forecast Bonus (USD)", "Target Milestone (USD)", "Forecast Milestone (USD)",
        "Annualized Equity (USD)", "Target Total Cash (Local)", "Target Total Cash (USD)",
        "Forecast Total Cash (Local)", "Forecast Total Cash (USD)", "Target TDC (USD)", "Forecast Incentive (USD)",
        "Calc Status", "Exception IDs",
    ]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))
    cols = {h: get_column_letter(i) for i, h in enumerate(headers, start=1)}

    rc = in_roster["cols"]
    fc = in_fac["cols"]
    f_last = in_fac["last_row"]
    sr_last = sr_meta["last_row"]
    sc = sr_meta["cols"]
    ms_last = ms_meta["last_row"]
    mc = ms_meta["cols"]
    eq_last = eq_meta["last_row"]
    ec = eq_meta["cols"]

    for idx, emp in enumerate(employees, start=2):
        # 1..13 Links to IN_Roster
        link_pairs = [
            (1, "Row Key", None),
            (2, "Employee ID", None),
            (3, "Country", None),
            (4, "City", None),
            (5, "Game Team", None),
            (6, "Job Family", None),
            (7, "Compensation Level", None),
            (8, "Hire Date", FMT_DATE),
            (9, "Termination Date", FMT_DATE),
            (10, "Worker Status", None),
            (11, "Currency", None),
            (12, "Base Pay", FMT_MONEY),
            (13, "Bonus Target Override", FMT_PCT),
        ]
        for c_i, src_h, fmt in link_pairs:
            ref = f"IN_Roster!{rc[src_h]}{idx}"
            if src_h in ("Compensation Level", "Termination Date", "Bonus Target Override"):
                formula = f'=IF({ref}="", "", {ref})'
            else:
                formula = f"={ref}"
            cell = ws.cell(idx, c_i, formula)
            cell.font = FONT_GREEN
            if fmt:
                cell.number_format = fmt

        # 14..22 Market & Range
        ws.cell(idx, 14, f'=IFERROR(INDEX(MapMarket, MATCH(C{idx}&"|"&D{idx}, MapKey, 0)), "UNMAPPED")').font = FONT_GREEN
        ws.cell(idx, 15, f'=IFERROR(INDEX(MapCcy, MATCH(C{idx}&"|"&D{idx}, MapKey, 0)), "")').font = FONT_GREEN
        ws.cell(idx, 16, f'=IF(OR(N{idx}="UNMAPPED", F{idx}="", G{idx}=""), "", N{idx}&"|"&F{idx}&"|"&G{idx})').font = FONT_BASE

        for c_i, sr_h in ((17, "Final Min"), (18, "Midpoint"), (19, "Final Max")):
            c = ws.cell(idx, c_i, f'=IF(P{idx}="", "", IFERROR(INDEX(\'Salary Ranges\'!${sc[sr_h]}$2:${sc[sr_h]}${sr_last}, MATCH(P{idx}, \'Salary Ranges\'!${sc["Range Key"]}$2:${sc["Range Key"]}${sr_last}, 0)), ""))')
            c.font = FONT_GREEN
            c.number_format = FMT_INT

        c_cr = ws.cell(idx, 20, f'=IF(AND(R{idx}<>"", K{idx}=O{idx}, L{idx}<>""), L{idx}/R{idx}, "")')
        c_cr.font = FONT_BASE
        c_cr.number_format = FMT_RATIO
        c_pen = ws.cell(idx, 21, f'=IF(T{idx}="", "", (L{idx}-Q{idx})/(S{idx}-Q{idx}))')
        c_pen.font = FONT_BASE
        c_pen.number_format = FMT_RATIO
        ws.cell(idx, 22, f'=IF(AND(O{idx}<>"", K{idx}<>O{idx}), "Not calculated (currency)", IF(T{idx}="", "Not calculated", IF(L{idx}<Q{idx}, "Below", IF(L{idx}>S{idx}, "Above", "Within"))))').font = FONT_BASE

        # 23..24 FX & Base USD
        c_fx = ws.cell(idx, 23, f'=IFERROR(INDEX(FxRate, MATCH(K{idx}, FxCcy, 0)), "")')
        c_fx.font = FONT_GREEN
        c_fx.number_format = FMT_RATIO
        c_busd = ws.cell(idx, 24, f'=IF(OR(W{idx}="", L{idx}=""), "", L{idx}/W{idx})')
        c_busd.font = FONT_BASE
        c_busd.number_format = FMT_MONEY

        # 25..27 Eligibility & Proration
        c_es = ws.cell(idx, 25, f'=IF(H{idx}="", "", MAX(H{idx}, PLAN_START))')
        c_es.font = FONT_BASE
        c_es.number_format = FMT_DATE
        c_ee = ws.cell(idx, 26, f'=IF(H{idx}="", "", MIN(IF(I{idx}="", PLAN_END, I{idx}), PLAN_END))')
        c_ee.font = FONT_BASE
        c_ee.number_format = FMT_DATE

        if p2 == "DAILY":
            pro_f = f'=IF(OR(Y{idx}="", Z{idx}=""), "", IF(AND(I{idx}<>"", I{idx}<H{idx}), 0, MAX(0, Z{idx}-Y{idx}+1)/(PLAN_END-PLAN_START+1)))'
        elif p2 == "MONTHLY":
            pro_f = f'=IF(OR(Y{idx}="", Z{idx}=""), "", IF(OR(Z{idx}<Y{idx}, AND(I{idx}<>"", I{idx}<H{idx})), 0, ((YEAR(Z{idx})-YEAR(Y{idx}))*12+MONTH(Z{idx})-MONTH(Y{idx})+1)/12))'
        else:
            pro_f = f'=IF(OR(Y{idx}="", Z{idx}=""), "", IF(AND(Z{idx}>=Y{idx}, OR(I{idx}="", I{idx}>=H{idx})), 1, 0))'
        c_pro = ws.cell(idx, 27, pro_f)
        c_pro.font = FONT_BASE
        c_pro.number_format = "0.0000"

        # 28..32 Bonus target & Factors
        c_bt = ws.cell(idx, 28, f'=IF(M{idx}<>"", M{idx}, IF(G{idx}="", "", IFERROR(INDEX(BonusTarget, MATCH(G{idx}, BonusLevel, 0)), "")))')
        c_bt.font = FONT_GREEN
        c_bt.number_format = FMT_PCT
        c_fc = ws.cell(idx, 29, f'=IFERROR(INDEX(IN_Factors!${fc["Factor"]}$2:${fc["Factor"]}${f_last}, MATCH("Company", IN_Factors!${fc["Factor Type"]}$2:${fc["Factor Type"]}${f_last}, 0)), "")')
        c_fc.font = FONT_GREEN
        c_fc.number_format = FMT_RATIO
        c_ft = ws.cell(idx, 30, f'=IFERROR(INDEX(IN_Factors!${fc["Factor"]}$2:${fc["Factor"]}${f_last}, MATCH("Game Team|"&E{idx}, IN_Factors!${fc["TypeKey"]}$2:${fc["TypeKey"]}${f_last}, 0)), "")')
        c_ft.font = FONT_GREEN
        c_ft.number_format = FMT_RATIO
        c_fi = ws.cell(idx, 31, f'=IFERROR(INDEX(IN_Factors!${fc["Factor"]}$2:${fc["Factor"]}${f_last}, MATCH("Individual|"&B{idx}, IN_Factors!${fc["TypeKey"]}$2:${fc["TypeKey"]}${f_last}, 0)), "")')
        c_fi.font = FONT_GREEN
        c_fi.number_format = FMT_RATIO
        c_pf = ws.cell(idx, 32, f'=IF(OR(AC{idx}="", AD{idx}="", AE{idx}=""), "", MIN(MAX(W_COMPANY*AC{idx}+W_TEAM*AD{idx}+W_INDIVIDUAL*AE{idx}, FACTOR_MIN), FACTOR_MAX))')
        c_pf.font = FONT_BASE
        c_pf.number_format = FMT_RATIO

        # 33..36 Local Bonus & Milestone
        core_ok = f'AND(B{idx}<>"", G{idx}<>"", L{idx}<>"", W{idx}<>"", AA{idx}<>"", AB{idx}<>"", AF{idx}<>"")'
        c_tbl = ws.cell(idx, 33, f'=IF({core_ok}, L{idx}*AB{idx}*AA{idx}, "")')
        c_tbl.font = FONT_BASE
        c_tbl.number_format = FMT_MONEY
        c_fbl = ws.cell(idx, 34, f'=IF(AG{idx}="", "", IF(AND(POLICY_P1="FORFEIT", I{idx}<>"", I{idx}<=PLAN_END), 0, AG{idx}*AF{idx}))')
        c_fbl.font = FONT_BASE
        c_fbl.number_format = FMT_MONEY
        c_tml = ws.cell(idx, 35, f'=IF({core_ok}, SUMIFS(\'Milestone Detail\'!${mc["Target (Local)"]}$2:${mc["Target (Local)"]}${ms_last}, \'Milestone Detail\'!${mc["Row Key"]}$2:${mc["Row Key"]}${ms_last}, A{idx}), "")')
        c_tml.font = FONT_GREEN
        c_tml.number_format = FMT_MONEY
        c_fml = ws.cell(idx, 36, f'=IF({core_ok}, SUMIFS(\'Milestone Detail\'!${mc["Forecast (Local)"]}$2:${mc["Forecast (Local)"]}${ms_last}, \'Milestone Detail\'!${mc["Row Key"]}$2:${mc["Row Key"]}${ms_last}, A{idx}), "")')
        c_fml.font = FONT_GREEN
        c_fml.number_format = FMT_MONEY

        # 37..40 USD Bonus & Milestone
        for dest_i, src_ltr in ((37, "AG"), (38, "AH"), (39, "AI"), (40, "AJ")):
            c = ws.cell(idx, dest_i, f'=IF(OR({src_ltr}{idx}="", W{idx}=""), "", {src_ltr}{idx}/W{idx})')
            c.font = FONT_BASE
            c.number_format = FMT_MONEY

        # 41 Annualized Equity USD
        c_eq = ws.cell(idx, 41, f'=SUMIFS(\'Equity Detail\'!${ec["Annualized (USD)"]}$2:${ec["Annualized (USD)"]}${eq_last}, \'Equity Detail\'!${ec["Attributed Row"]}$2:${ec["Attributed Row"]}${eq_last}, A{idx})')
        c_eq.font = FONT_GREEN
        c_eq.number_format = FMT_MONEY

        # 42..47 Totals
        c_ttcl = ws.cell(idx, 42, f'=IF(OR(AG{idx}="", AI{idx}=""), "", L{idx}+AG{idx}+AI{idx})')
        c_ttcl.font = FONT_BASE
        c_ttcl.number_format = FMT_MONEY
        c_ttcu = ws.cell(idx, 43, f'=IF(OR(AP{idx}="", W{idx}=""), "", AP{idx}/W{idx})')
        c_ttcu.font = FONT_BASE
        c_ttcu.number_format = FMT_MONEY
        c_ftcl = ws.cell(idx, 44, f'=IF(OR(AH{idx}="", AJ{idx}=""), "", L{idx}+AH{idx}+AJ{idx})')
        c_ftcl.font = FONT_BASE
        c_ftcl.number_format = FMT_MONEY
        c_ftcu = ws.cell(idx, 45, f'=IF(OR(AR{idx}="", W{idx}=""), "", AR{idx}/W{idx})')
        c_ftcu.font = FONT_BASE
        c_ftcu.number_format = FMT_MONEY
        c_tdc = ws.cell(idx, 46, f'=IF(AQ{idx}="", "", AQ{idx}+AO{idx})')
        c_tdc.font = FONT_BASE
        c_tdc.number_format = FMT_MONEY
        c_finc = ws.cell(idx, 47, f'=IF(OR(AL{idx}="", AN{idx}=""), "", AL{idx}+AN{idx})')
        c_finc.font = FONT_BASE
        c_finc.number_format = FMT_MONEY

        # 48..49 Engine status & exception IDs (gray)
        ws.cell(idx, 48, emp["calc_status"]).font = FONT_GRAY
        ws.cell(idx, 49, ", ".join(emp["exception_ids"])).font = FONT_GRAY

        for c_i in range(1, len(headers) + 1):
            ws.cell(idx, c_i).border = BORDER_CELL

    last_row = len(employees) + 1
    _apply_table_chrome(ws, 1, len(headers), max(2, last_row))
    _autosize_columns(ws)
    return {"cols": cols, "last_row": last_row}


def _write_payroll_draft_tab(
    ws,
    in_pay: dict[str, Any],
    emp_meta: dict[str, Any],
    ms_meta: dict[str, Any],
    lines: list[dict[str, Any]],
) -> dict[str, Any]:
    headers = [
        "Line ID", "Row Key", "Employee ID", "Country", "Game Team", "Payment Code", "Milestone",
        "Amount (Local)", "Pay Currency", "Amount (USD)",
        "Payroll Period", "Cutoff Date", "Payment Date", "Payment Currency", "Required Approval",
        "Status", "Reason", "Release Control",
        "People Approver", "Finance Approver", "Game Approver", "Sign-off Date",
    ]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))
    cols = {h: get_column_letter(i) for i, h in enumerate(headers, start=1)}

    ec = emp_meta["cols"]
    e_last = emp_meta["last_row"]
    mc = ms_meta["cols"]
    pc = in_pay["cols"]
    p_last = in_pay["last_row"]

    for idx, line in enumerate(lines, start=2):
        ws.cell(idx, 1, line["line_id"]).font = FONT_GRAY
        ws.cell(idx, 2, line["row_key"]).font = FONT_GRAY
        ws.cell(idx, 3, f"=INDEX('Employee Calc'!${ec['Employee ID']}$2:${ec['Employee ID']}${e_last}, MATCH(B{idx}, 'Employee Calc'!${ec['Row Key']}$2:${ec['Row Key']}${e_last}, 0))").font = FONT_GREEN
        ws.cell(idx, 4, f"=INDEX('Employee Calc'!${ec['Country']}$2:${ec['Country']}${e_last}, MATCH(B{idx}, 'Employee Calc'!${ec['Row Key']}$2:${ec['Row Key']}${e_last}, 0))").font = FONT_GREEN
        ws.cell(idx, 5, f"=INDEX('Employee Calc'!${ec['Game Team']}$2:${ec['Game Team']}${e_last}, MATCH(B{idx}, 'Employee Calc'!${ec['Row Key']}$2:${ec['Row Key']}${e_last}, 0))").font = FONT_GREEN
        ws.cell(idx, 6, line["payment_code"]).font = FONT_GRAY
        ws.cell(idx, 7, line["milestone"]).font = FONT_GRAY

        if line["payment_code"] == "BONUS-ANN":
            raw_expr = f"INDEX('Employee Calc'!${ec['Forecast Bonus (Local)']}$2:${ec['Forecast Bonus (Local)']}${e_last}, MATCH(B{idx}, 'Employee Calc'!${ec['Row Key']}$2:${ec['Row Key']}${e_last}, 0))"
        else:
            ms_r = line["milestone_index"]
            raw_expr = f"'Milestone Detail'!{mc['Forecast (Local)']}{ms_r}"

        c_loc = ws.cell(idx, 8, f"=ROUND({raw_expr}, 2)")
        c_loc.font = FONT_GREEN
        c_loc.number_format = FMT_MONEY
        ws.cell(idx, 9, f"=INDEX('Employee Calc'!${ec['Pay Currency']}$2:${ec['Pay Currency']}${e_last}, MATCH(B{idx}, 'Employee Calc'!${ec['Row Key']}$2:${ec['Row Key']}${e_last}, 0))").font = FONT_GREEN
        c_usd = ws.cell(idx, 10, f"=ROUND(({raw_expr})/INDEX(FxRate, MATCH(I{idx}, FxCcy, 0)), 2)")
        c_usd.font = FONT_GREEN
        c_usd.number_format = FMT_MONEY

        pay_key_expr = f'D{idx}&"|"&WORKER_TYPE_DEFAULT&"|"&INDEX(IN_Roster!$N$2:$N${e_last}, MATCH(B{idx}, IN_Roster!$B$2:$B${e_last}, 0))&"|"&F{idx}'
        for c_i, p_h, fmt in (
            (11, "Payroll Period", None),
            (12, "Cutoff Date", FMT_DATE),
            (13, "Payment Date", FMT_DATE),
            (14, "Payment Currency", None),
            (15, "Required Approval", None),
        ):
            c = ws.cell(idx, c_i, f'=IFERROR(INDEX(IN_Payroll!${pc[p_h]}$2:${pc[p_h]}${p_last}, MATCH({pay_key_expr}, IN_Payroll!${pc["MapKey"]}$2:${pc["MapKey"]}${p_last}, 0)), "")')
            c.font = FONT_GREEN
            if fmt:
                c.number_format = fmt

        ws.cell(idx, 16, line["status"]).font = FONT_GRAY
        ws.cell(idx, 17, line["reason"]).font = FONT_GRAY
        ws.cell(idx, 18, line["release_control"]).font = FONT_GRAY

        for s_col in (19, 20, 21, 22):
            sc = ws.cell(idx, s_col, "")
            sc.fill = FILL_YELLOW
            sc.font = FONT_BASE
        for c_i in range(1, len(headers) + 1):
            ws.cell(idx, c_i).border = BORDER_CELL

    last_row = len(lines) + 1
    _apply_table_chrome(ws, 1, len(headers), max(2, last_row))
    _autosize_columns(ws)
    return {"cols": cols, "last_row": last_row}


def _write_crosscheck_tab(
    ws,
    emp_meta: dict[str, Any],
    employees: list[dict[str, Any]],
) -> dict[str, Any]:
    """Write Cross-Check tab comparing live Excel formulas against engine values."""
    ws.cell(1, 1, "Workbook Formula Cross-Check (RC-15)").font = FONT_TITLE
    ws.cell(2, 1, "Total FAILs").font = FONT_BOLD
    ws.cell(2, 3, "Status").font = FONT_BOLD

    headers = ["Row Key", "Employee ID", "Metric", "Kind", "Formula Value", "Engine Value", "Difference", "Status"]
    hdr_row = 4
    for i, h in enumerate(headers, start=1):
        ws.cell(hdr_row, i, h)
    _style_header_row(ws, hdr_row, len(headers))

    ec = emp_meta["cols"]
    metrics = [
        ("Range Min", "range_min", "money"),
        ("Range Mid", "range_mid", "money"),
        ("Range Max", "range_max", "money"),
        ("Compa-ratio", "compa_ratio", "ratio"),
        ("Penetration", "penetration", "ratio"),
        ("Base Pay (USD)", "base_usd", "money"),
        ("Proration", "proration", "ratio"),
        ("Target Bonus (Local)", "target_bonus_local", "money"),
        ("Forecast Bonus (Local)", "forecast_bonus_local", "money"),
        ("Target Milestone (Local)", "target_milestone_local", "money"),
        ("Forecast Milestone (Local)", "forecast_milestone_local", "money"),
        ("Annualized Equity (USD)", "annualized_equity_usd", "money"),
        ("Target Total Cash (USD)", "target_total_cash_usd", "money"),
        ("Target TDC (USD)", "target_tdc_usd", "money"),
        ("Forecast Incentive (USD)", "forecast_incentive_usd", "money"),
    ]

    r = hdr_row + 1
    for emp in employees:
        tab_r = emp["tab_row"]
        for col_name, eng_key, kind in metrics:
            ws.cell(r, 1, emp["row_key"]).font = FONT_BASE
            ws.cell(r, 2, emp["employee_id"]).font = FONT_BASE
            ws.cell(r, 3, col_name).font = FONT_BASE
            ws.cell(r, 4, kind).font = FONT_BASE
            c_f = ws.cell(r, 5, f"='Employee Calc'!{ec[col_name]}{tab_r}")
            c_f.font = FONT_GREEN
            eng_val = emp[eng_key]
            c_e = ws.cell(r, 6, "" if eng_val is None else _to_excel_val(eng_val))
            c_e.font = FONT_GRAY
            if kind == "ratio":
                c_f.number_format = FMT_RATIO
                c_e.number_format = FMT_RATIO
            else:
                c_f.number_format = FMT_MONEY
                c_e.number_format = FMT_MONEY
            c_d = ws.cell(r, 7, f'=IF(AND(E{r}="", F{r}=""), 0, IF(OR(E{r}="", F{r}=""), 999999, ABS(E{r}-F{r})))')
            c_d.font = FONT_BASE
            c_d.number_format = "0.0000"
            ws.cell(r, 8, f'=IF(G{r}<=IF(D{r}="ratio", 0.0001, TOLERANCE_USD), "PASS", "FAIL")').font = FONT_BASE
            for c_i in range(1, 9):
                ws.cell(r, c_i).border = BORDER_CELL
            r += 1

    last_row = r - 1
    c_fails = ws.cell(2, 2, f'=COUNTIF(H{hdr_row + 1}:H{last_row}, "FAIL")')
    c_fails.font = FONT_BOLD
    c_stat = ws.cell(2, 4, '=IF(B2=0, "PASS", "FAIL")')
    c_stat.font = FONT_BOLD

    _apply_table_chrome(ws, hdr_row, len(headers), last_row)
    _autosize_columns(ws)
    return {"fail_count_cell": "B2", "last_row": last_row}


def _auto_fit_merged_textbox(ws, start_row: int, end_row: int, text: str, chars_per_line: int = 135) -> None:
    """Distribute dynamic row height across merged rows so wrapped text never clips."""
    total_lines = 0
    for para in (text or "").splitlines():
        total_lines += max(1, (len(para) + chars_per_line - 1) // chars_per_line)
    total_pts = max(84, total_lines * 15 + 16)
    num_rows = max(1, end_row - start_row + 1)
    per_row = round(total_pts / num_rows, 1)
    for r in range(start_row, end_row + 1):
        ws.row_dimensions[r].height = per_row


def _write_executive_summary_tab(
    ws,
    emp_meta: dict[str, Any],
    pay_meta: dict[str, Any],
    rules: ParsedRules,
    policies: PolicyConfig,
    engine_result: dict[str, Any],
    reconciliation: dict[str, Any],
    policy_impact: list[dict[str, Any]],
    recommendations_text: str,
) -> None:
    ec = emp_meta["cols"]
    e_last = emp_meta["last_row"]
    pc = pay_meta["cols"]
    p_last = pay_meta["last_row"]

    ws.cell(1, 1, "Starfall Interactive — Compensation Executive Summary").font = FONT_TITLE
    ws.cell(2, 1, DRAFT_BANNER_TEXT).font = FONT_BANNER
    ws.cell(2, 1).fill = FILL_BANNER
    ws.merge_cells("A2:H2")

    banner = reconciliation["banner"]
    ws.cell(3, 1, f"Reconciliation Status: {banner}").font = FONT_PASS if banner == "ALL CHECKS PASS" else FONT_FAIL
    ws.cell(3, 1).fill = FILL_PASS if banner == "ALL CHECKS PASS" else FILL_FAIL
    ws.cell(3, 4, f"CEO Requirement: {rules.required_executive_output}").font = FONT_BASE

    # KPIs block (live formulas)
    ws.cell(5, 1, "1. Cost & Headcount Summary (Reporting Currency)").font = FONT_SECTION
    kpi_rows = [
        ("Headcount (roster rows)", f"=COUNTA('Employee Calc'!{ec['Row Key']}2:{ec['Row Key']}{e_last})", FMT_INT),
        ("Calculated / Provisional / Blocked", f'=COUNTIF(\'Employee Calc\'!{ec["Calc Status"]}2:{ec["Calc Status"]}{e_last},"Calculated")&" / "&COUNTIF(\'Employee Calc\'!{ec["Calc Status"]}2:{ec["Calc Status"]}{e_last},"Provisional")&" / "&COUNTIF(\'Employee Calc\'!{ec["Calc Status"]}2:{ec["Calc Status"]}{e_last},"Blocked")', None),
        ("Total Base Pay (USD)", f"=SUM('Employee Calc'!{ec['Base Pay (USD)']}2:{ec['Base Pay (USD)']}{e_last})", FMT_MONEY),
        ("Target Bonus (USD)", f"=SUM('Employee Calc'!{ec['Target Bonus (USD)']}2:{ec['Target Bonus (USD)']}{e_last})", FMT_MONEY),
        ("Forecast Bonus (USD)", f"=SUM('Employee Calc'!{ec['Forecast Bonus (USD)']}2:{ec['Forecast Bonus (USD)']}{e_last})", FMT_MONEY),
        ("Target Milestone (USD)", f"=SUM('Employee Calc'!{ec['Target Milestone (USD)']}2:{ec['Target Milestone (USD)']}{e_last})", FMT_MONEY),
        ("Forecast Milestone (USD)", f"=SUM('Employee Calc'!{ec['Forecast Milestone (USD)']}2:{ec['Forecast Milestone (USD)']}{e_last})", FMT_MONEY),
        ("Forecast Incentive Total (USD)", f"=SUM('Employee Calc'!{ec['Forecast Incentive (USD)']}2:{ec['Forecast Incentive (USD)']}{e_last})", FMT_MONEY),
        ("Annualized Equity (USD)", f"=SUM('Employee Calc'!{ec['Annualized Equity (USD)']}2:{ec['Annualized Equity (USD)']}{e_last})", FMT_MONEY),
        ("Target TDC (USD)", f"=SUM('Employee Calc'!{ec['Target TDC (USD)']}2:{ec['Target TDC (USD)']}{e_last})", FMT_MONEY),
        ("Range Status (Below / Within / Above)", f'=COUNTIF(\'Employee Calc\'!{ec["Range Status"]}2:{ec["Range Status"]}{e_last},"Below")&" / "&COUNTIF(\'Employee Calc\'!{ec["Range Status"]}2:{ec["Range Status"]}{e_last},"Within")&" / "&COUNTIF(\'Employee Calc\'!{ec["Range Status"]}2:{ec["Range Status"]}{e_last},"Above")', None),
    ]
    r = 6
    for label, formula, fmt in kpi_rows:
        ws.cell(r, 1, label).font = FONT_BOLD if "Total" in label or "TDC" in label else FONT_BASE
        c = ws.cell(r, 2, formula)
        c.font = FONT_GREEN
        if fmt:
            c.number_format = fmt
        ws.cell(r, 1).border = BORDER_CELL
        c.border = BORDER_CELL
        r += 1

    # Payroll summary (cols D..F)
    ws.cell(5, 4, "2. Payroll Draft Status (NOT RELEASED)").font = FONT_SECTION
    for i, h in enumerate(["Status", "Lines", "Amount (USD)"], start=4):
        ws.cell(6, i, h)
    _style_header_row(ws, 6, 6)
    # Restore cols 1-3 row 6 style
    ws.cell(6, 1).fill = PatternFill(fill_type=None)
    ws.cell(6, 1).font = FONT_BASE
    ws.cell(6, 2).fill = PatternFill(fill_type=None)
    ws.cell(6, 2).font = FONT_GREEN
    ws.cell(6, 3).fill = PatternFill(fill_type=None)

    for idx_p, st in enumerate(("Ready", "Hold", "Rejected"), start=7):
        ws.cell(idx_p, 4, st).font = FONT_BOLD
        c_cnt = ws.cell(idx_p, 5, f'=COUNTIF(\'Payroll Draft\'!${pc["Status"]}$2:${pc["Status"]}${p_last}, "{st}")')
        c_cnt.font = FONT_GREEN
        c_cnt.number_format = FMT_INT
        c_usd = ws.cell(idx_p, 6, f'=SUMIFS(\'Payroll Draft\'!${pc["Amount (USD)"]}$2:${pc["Amount (USD)"]}${p_last}, \'Payroll Draft\'!${pc["Status"]}$2:${pc["Status"]}${p_last}, "{st}")')
        c_usd.font = FONT_GREEN
        c_usd.number_format = FMT_MONEY
        for cc in (4, 5, 6):
            ws.cell(idx_p, cc).border = BORDER_CELL

    # Envelopes table (live SUMIFS)
    env_start = r + 1
    ws.cell(env_start, 1, "3. Incentive Cost Envelopes & Controlled Reduction Scenario (USD)").font = FONT_SECTION
    env_hdr = env_start + 1
    env_headers = ["Scope", "Envelope (USD)", "Forecast (USD)", "Variance (USD)", "% Used", "Scenario (USD)", "Scenario Variance", "Status"]
    for i, h in enumerate(env_headers, start=1):
        ws.cell(env_hdr, i, h)
    _style_header_row(ws, env_hdr, len(env_headers))

    er = env_hdr + 1
    for env in engine_result["envelopes"]:
        scope = env["scope"]
        kind = env["scope_kind"]
        ws.cell(er, 1, scope).font = FONT_BOLD if kind == "Global" else FONT_BASE
        c_env = ws.cell(er, 2, _to_excel_val(env["envelope_usd"]))
        c_env.font = FONT_BLUE
        c_env.number_format = FMT_MONEY

        if kind == "Global":
            fcst_f = f"=SUM('Employee Calc'!{ec['Forecast Incentive (USD)']}2:{ec['Forecast Incentive (USD)']}{e_last})"
        elif kind == "Country":
            fcst_f = f'=SUMIFS(\'Employee Calc\'!${ec["Forecast Incentive (USD)"]}$2:${ec["Forecast Incentive (USD)"]}${e_last}, \'Employee Calc\'!${ec["Country"]}$2:${ec["Country"]}${e_last}, A{er})'
        else:
            fcst_f = f'=SUMIFS(\'Employee Calc\'!${ec["Forecast Incentive (USD)"]}$2:${ec["Forecast Incentive (USD)"]}${e_last}, \'Employee Calc\'!${ec["Game Team"]}$2:${ec["Game Team"]}${e_last}, A{er})'
        c_fc = ws.cell(er, 3, fcst_f)
        c_fc.font = FONT_GREEN
        c_fc.number_format = FMT_MONEY
        c_va = ws.cell(er, 4, f"=B{er}-C{er}")
        c_va.font = FONT_BASE
        c_va.number_format = FMT_MONEY
        c_pu = ws.cell(er, 5, f"=IF(B{er}=0, 0, C{er}/B{er})")
        c_pu.font = FONT_BASE
        c_pu.number_format = FMT_PCT
        c_sc = ws.cell(er, 6, f"=C{er}*(1-SCENARIO_CUT)")
        c_sc.font = FONT_BASE
        c_sc.number_format = FMT_MONEY
        c_sv = ws.cell(er, 7, f"=B{er}-F{er}")
        c_sv.font = FONT_BASE
        c_sv.number_format = FMT_MONEY
        ws.cell(er, 8, f'=IF(C{er}<=B{er}, "Within", "Over")').font = FONT_BASE
        for cc in range(1, 9):
            ws.cell(er, cc).border = BORDER_CELL
        er += 1

    # Key Risks (Blocking & Warning)
    risk_row = er + 1
    ws.cell(risk_row, 1, "4. Key Risks & Unresolved Blocking Items").font = FONT_SECTION
    rr = risk_row + 1
    top_risks = [e for e in engine_result["exceptions"] if e["severity"] == "Blocking"][:8]
    for ex in top_risks:
        ws.cell(rr, 1, f"{ex['exception_id']} [{ex['owner']}]").font = FONT_BOLD
        ws.cell(rr, 2, f"{ex['detail']} — {ex['treatment']}").font = FONT_GRAY
        ws.merge_cells(start_row=rr, start_column=2, end_row=rr, end_column=8)
        rr += 1

    # Unresolved Policy Decisions
    pol_row = rr + 1
    ws.cell(pol_row, 1, "5. Unresolved Policy Decisions").font = FONT_SECTION
    pr = pol_row + 1
    for pol_key, meta in policies.metadata.items():
        alts = [x for x in policy_impact if x["policy"] == pol_key]
        alt_str = "; ".join(f"{a['alternative']}: ΔFcst {a['delta_forecast_incentive_usd']:+.2f} USD" for a in alts)
        ws.cell(pr, 1, pol_key).font = FONT_BOLD
        ws.cell(pr, 2, f"Default={meta['value']} | Owner={meta['owner']} | {alt_str}").font = FONT_GRAY
        ws.merge_cells(start_row=pr, start_column=2, end_row=pr, end_column=8)
        pr += 1

    # 6. Recommendations (engine baseline; enriched with validated agent recommendations by render_report.py)
    rec_row = pr + 1
    ws.cell(rec_row, 1, "6. Recommendations (validated agent review / engine baseline)").font = FONT_SECTION
    c_rec = ws.cell(rec_row + 1, 1, recommendations_text)
    c_rec.font = FONT_BASE
    c_rec.fill = FILL_ZEBRA
    c_rec.alignment = Alignment(wrap_text=True, vertical="top")
    ws.merge_cells(start_row=rec_row + 1, start_column=1, end_row=rec_row + 5, end_column=8)
    _auto_fit_merged_textbox(ws, rec_row + 1, rec_row + 5, recommendations_text)

    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    _autosize_columns(ws)


def build_workbook(
    *,
    output_path: Path,
    run_id: str,
    loaded: LoadedData,
    rules: ParsedRules,
    policies: PolicyConfig,
    controls: dict[str, Any],
    engine_result: dict[str, Any],
    reconciliation: dict[str, Any],
    policy_impact: list[dict[str, Any]],
    integrity_info: dict[str, Any],
    paths_dict: dict[str, str],
    agent_version: str = "1.0.0",
    recommendations_path: Path | None = None,
) -> dict[str, Any]:
    """Generate Starfall_Comp_Model.xlsx with live formulas, attempt headless recalc, and run Cross-Check."""
    wb = openpyxl.Workbook()
    ws_start = wb.active
    ws_start.title = "Start Here"

    # Pre-create main tabs in exact §13.2 order
    ws_exec = wb.create_sheet("Executive Summary")
    ws_assump = wb.create_sheet("Assumptions")
    ws_flow = wb.create_sheet("Data Flow")
    ws_ranges = wb.create_sheet("Salary Ranges")
    ws_emp = wb.create_sheet("Employee Calc")
    ws_ms = wb.create_sheet("Milestone Detail")
    ws_eq = wb.create_sheet("Equity Detail")
    ws_pay = wb.create_sheet("Payroll Draft")
    ws_ex = wb.create_sheet("Exceptions")
    ws_rec = wb.create_sheet("Reconciliation")
    ws_cc = wb.create_sheet("Cross-Check")
    ws_pol = wb.create_sheet("Policy Impact")
    ws_log = wb.create_sheet("Run Log")

    # 15+ Input tabs first so their column maps exist
    in_meta = _write_input_tabs(wb, loaded)

    # Assumptions + Defined Names
    _write_assumptions_tab(wb, ws_assump, rules, policies, controls)

    # Core calculation tabs (live formulas)
    sr_meta = _write_salary_ranges_tab(ws_ranges, in_meta["IN_Market"], engine_result["salary_ranges"])
    ms_meta = _write_milestone_detail_tab(ws_ms, in_meta["IN_Roster"], in_meta["IN_Milestones"], engine_result["milestone_lines"])
    eq_meta = _write_equity_detail_tab(ws_eq, in_meta["IN_Equity"], engine_result["equity_rows"], policies.get("P6_equity_annualization"))
    emp_meta = _write_employee_calc_tab(
        ws_emp,
        in_meta["IN_Roster"],
        in_meta["IN_Factors"],
        sr_meta,
        ms_meta,
        eq_meta,
        engine_result["employees"],
        policies.get("P2_proration_method"),
    )
    pay_meta = _write_payroll_draft_tab(ws_pay, in_meta["IN_Payroll"], emp_meta, ms_meta, engine_result["payroll"]["lines"])
    cc_meta = _write_crosscheck_tab(ws_cc, emp_meta, engine_result["employees"])

    # Exceptions tab
    ex_headers = [
        "Exception ID", "Key", "Family", "Code", "Severity", "Category",
        "Source File", "Source Sheet", "Source Rows", "Record", "Field",
        "Detail", "Rule Ref", "Treatment", "Owner", "Blocks Payroll", "Scope", "Workbook Ref", "Agent Review",
    ]
    ws_ex.append(ex_headers)
    _style_header_row(ws_ex, 1, len(ex_headers))
    for r_i, ex in enumerate(engine_result["exceptions"], start=2):
        vals = [
            ex["exception_id"], ex["key"], ex["family"], ex["code"], ex["severity"], ex["category"],
            ex["source_file"], ex["source_sheet"], ",".join(str(x) for x in ex["source_rows"]),
            ex["record"], ex["field"], ex["detail"], ex["rule_ref"], ex["treatment"],
            ex["owner"], "Yes" if ex["blocks_payroll"] else "No", ex["scope"], ex["workbook_ref"],
            f"See Agent_Review_Report.md › {ex['exception_id']}" if ex["severity"] in ("Blocking", "Warning") else "Info only",
        ]
        for c_i, v in enumerate(vals, start=1):
            c = ws_ex.cell(r_i, c_i, v)
            c.font = FONT_GRAY
            c.border = BORDER_CELL
    _apply_table_chrome(ws_ex, 1, len(ex_headers), max(2, len(engine_result["exceptions"]) + 1))
    _autosize_columns(ws_ex)

    # Reconciliation tab (with live formula for RC-15 reading Cross-Check!B2)
    rec_headers = ["Check ID", "Description", "Expected", "Actual", "Difference", "Status", "Notes"]
    ws_rec.append(rec_headers)
    _style_header_row(ws_rec, 1, len(rec_headers))
    for r_i, rc in enumerate(reconciliation["checks"], start=2):
        ws_rec.cell(r_i, 1, rc["id"]).font = FONT_BOLD
        ws_rec.cell(r_i, 2, rc["description"]).font = FONT_BASE
        ws_rec.cell(r_i, 3, rc["expected"]).font = FONT_GRAY
        if rc["id"] == "RC-15":
            ws_rec.cell(r_i, 4, f"='Cross-Check'!{cc_meta['fail_count_cell']}").font = FONT_GREEN
            ws_rec.cell(r_i, 5, f"=D{r_i}").font = FONT_BASE
            ws_rec.cell(r_i, 6, f'=IF(D{r_i}=0, "PASS", "FAIL")').font = FONT_BASE
        else:
            ws_rec.cell(r_i, 4, rc["actual"]).font = FONT_GRAY
            ws_rec.cell(r_i, 5, rc["difference"]).font = FONT_GRAY
            ws_rec.cell(r_i, 6, rc["status"]).font = FONT_PASS if rc["status"] == "PASS" else FONT_FAIL
        ws_rec.cell(r_i, 7, rc["note"]).font = FONT_BASE
        for c_i in range(1, 8):
            ws_rec.cell(r_i, c_i).border = BORDER_CELL
    _apply_table_chrome(ws_rec, 1, len(rec_headers), max(2, len(reconciliation["checks"]) + 1))
    _autosize_columns(ws_rec)

    # Policy Impact tab
    pi_headers = [
        "Policy", "Active Default", "Alternative", "Owner",
        "Delta Forecast Incentive (USD)", "Alternative Forecast (USD)",
        "Delta Equity (USD)", "Alternative Equity (USD)",
        "Delta Target TDC (USD)", "Delta Ready Lines", "Delta Hold Lines",
    ]
    ws_pol.append(pi_headers)
    _style_header_row(ws_pol, 1, len(pi_headers))
    for r_i, row in enumerate(policy_impact, start=2):
        vals = [
            row["policy"], row["current_value"], row["alternative"], row["owner"],
            row["delta_forecast_incentive_usd"], row["alt_forecast_incentive_usd"],
            row["delta_equity_usd"], row["alt_equity_usd"],
            row["delta_target_tdc_usd"], row["delta_ready_lines"], row["delta_hold_lines"],
        ]
        for c_i, v in enumerate(vals, start=1):
            c = ws_pol.cell(r_i, c_i, _to_excel_val(v))
            c.font = FONT_GRAY
            c.border = BORDER_CELL
            if c_i in (5, 6, 7, 8, 9):
                c.number_format = FMT_MONEY
    _apply_table_chrome(ws_pol, 1, len(pi_headers), max(2, len(policy_impact) + 1))
    _autosize_columns(ws_pol)

    # Data Flow tab
    df_headers = ["Source Key", "Source File", "Input Tab", "Calculation Tab(s)", "Output(s)", "Control / Check"]
    ws_flow.append(df_headers)
    _style_header_row(ws_flow, 1, len(df_headers))
    flow_rows = [
        ("roster", loaded.sources["roster"].filename, "IN_Roster (no names)", "Employee Calc, Milestone Detail", "Payroll Draft, Executive Summary", "RC-01, RC-03..09, V9 Data Minimization"),
        ("market", loaded.sources["market"].filename, "IN_Market", "Salary Ranges, Employee Calc", "Executive Summary", "RC-02, Guardrails (P4), STR-PCT-ORDER"),
        ("incentives", loaded.sources["incentives"].filename, "IN_Factors, IN_Milestones, IN_PlanRules", "Employee Calc, Milestone Detail", "Payroll Draft, Executive Summary", "RC-08, RC-14, Approval Status Gate"),
        ("equity", loaded.sources["equity"].filename, "IN_Equity", "Equity Detail, Employee Calc", "Executive Summary", "RC-11, RC-12, 11-Rule Inclusion"),
        ("payroll", loaded.sources["payroll"].filename, "IN_Payroll", "Payroll Draft", "payroll_draft.csv", "RC-06..09, Human Sign-off Columns"),
        ("controls", loaded.sources["controls"].filename, "IN_CEO, IN_Finance, IN_Dictionary", "Assumptions, Salary Ranges, Executive Summary", "All Tabs", "RC-10, RC-13, RC-15, RC-16"),
    ]
    for r_i, fr in enumerate(flow_rows, start=2):
        for c_i, v in enumerate(fr, start=1):
            c = ws_flow.cell(r_i, c_i, v)
            c.font = FONT_BASE
            c.border = BORDER_CELL
    _apply_table_chrome(ws_flow, 1, len(df_headers), len(flow_rows) + 1)
    _autosize_columns(ws_flow)

    # Run Log tab
    ws_log.append(["Field", "Value"])
    _style_header_row(ws_log, 1, 2)
    log_rows = [
        ("Run ID", run_id),
        ("Model Version", MODEL_VERSION),
        ("Agent Version", agent_version),
        ("Policy Version", policies.policy_version),
        ("Controls Version", controls["controls_version"]),
        ("Code Integrity", integrity_info.get("status", "NO_MANIFEST")),
        ("Data Folder", paths_dict.get("data", "")),
        ("Results Folder", paths_dict.get("results", "")),
        ("Memory Folder", paths_dict.get("memory", "")),
    ]
    for src_key, src in loaded.sources.items():
        total_rows = sum(src.row_counts.values())
        log_rows.append((f"Input [{src_key}]", f"{src.filename} | rows={total_rows} | sha256={src.sha256_before}"))
    for r_i, (k, v) in enumerate(log_rows, start=2):
        ws_log.cell(r_i, 1, k).font = FONT_BOLD
        ws_log.cell(r_i, 2, v).font = FONT_BASE
        ws_log.cell(r_i, 1).border = BORDER_CELL
        ws_log.cell(r_i, 2).border = BORDER_CELL
    _autosize_columns(ws_log)

    # Dynamic baseline recommendations derived strictly from engine results (enriched by render_report.py after V1-V11)
    blocking_n = sum(1 for e in engine_result["exceptions"] if e["severity"] == "Blocking")
    ps = engine_result["payroll"]["summary"]
    global_env = next((e for e in engine_result["envelopes"] if e["scope"] == "Global"), None)
    over_envs = [e["scope"] for e in engine_result["envelopes"] if e["status"] == "Over"]
    env_msg = (
        f"Envelopes over budget ({', '.join(over_envs)}); apply reduction scenario before Finance sign-off."
        if over_envs
        else (
            f"All incentive envelopes are within budget (Global at {float(global_env['pct_used']) * 100:.1f}%); "
            "review controlled reduction scenario before final Finance sign-off."
            if global_env
            else "Review cost envelopes before final Finance sign-off."
        )
    )
    rec_text = (
        f"1. Payroll governance: {ps['ready']} lines are Ready for human sign-off and {ps['hold']} lines are on Hold "
        f"({blocking_n} Blocking exception(s) require owner resolution before release; nothing has been released).\n"
        f"2. Budget posture: {env_msg}\n"
        "3. Policy & review follow-up: confirm open policy defaults (P1-P6) with their owners and see Agent_Review_Report.md for item-by-item actions."
    )
    _write_executive_summary_tab(
        ws_exec, emp_meta, pay_meta, rules, policies, engine_result, reconciliation, policy_impact, rec_text
    )

    # Start Here tab
    ws_start.cell(1, 1, "Starfall Interactive — Compensation Review Model").font = FONT_TITLE
    ws_start.cell(2, 1, DRAFT_BANNER_TEXT).font = FONT_BANNER
    ws_start.cell(2, 1).fill = FILL_BANNER
    ws_start.merge_cells("A2:E2")
    meta_rows = [
        ("Run ID", run_id),
        ("Model / Agent / Policy / Controls", f"v{MODEL_VERSION} / v{agent_version} / v{policies.policy_version} / v{controls['controls_version']}"),
        ("Code Integrity", integrity_info.get("status", "NO_MANIFEST")),
        ("Reconciliation Banner", reconciliation["banner"]),
        ("Color Legend", "Blue = source input | Black = same-sheet formula | Green = cross-sheet formula | Gray = engine status/flag | Yellow = human input"),
        ("Source Immutability (RC-16)", "Original source files in input/ are NEVER modified. Any human corrections are stored in memory/decisions.csv and exported as working copies inside output/<RUN_ID>/working_copies/."),
        ("Privacy Control (A16 / V9)", "No employee names appear anywhere in this workbook. Use Employee ID and Row Key."),
    ]
    for r_i, (k, v) in enumerate(meta_rows, start=4):
        ws_start.cell(r_i, 1, k).font = FONT_BOLD
        c_v = ws_start.cell(r_i, 2, v)
        c_v.font = FONT_PASS if v in ("ALL CHECKS PASS", "VERIFIED") else (FONT_FAIL if v in ("MODIFIED", "CHECK FAILURES – DO NOT USE") else FONT_BASE)
        ws_start.cell(r_i, 1).border = BORDER_CELL
        c_v.border = BORDER_CELL
    ws_start.cell(11, 1, "Tab Map").font = FONT_SECTION
    for idx_t, name in enumerate(wb.sheetnames, start=12):
        ws_start.cell(idx_t, 1, idx_t - 11).font = FONT_BASE
        ws_start.cell(idx_t, 2, name).font = FONT_BOLD
    _autosize_columns(ws_start)

    wb.calculation.fullCalcOnLoad = True
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)

    # Attempt headless recalculation with LibreOffice if available (§13.5)
    recalc_info = _recalculate_and_crosscheck(output_path, cc_meta["fail_count_cell"])
    return recalc_info


def _recalculate_and_crosscheck(workbook_path: Path, fail_cell: str) -> dict[str, Any]:
    soffice = _find_libreoffice()
    if not soffice:
        return {"status": "NOT_AVAILABLE", "crosscheck_fails": None}

    with tempfile.TemporaryDirectory(prefix="starfall_recalc_") as tmp_dir:
        proc = subprocess.run(
            [soffice, "--headless", "--convert-to", "xlsx", "--outdir", tmp_dir, str(workbook_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        converted = Path(tmp_dir) / workbook_path.name
        if proc.returncode != 0 or not converted.is_file():
            return {"status": "FAILED", "crosscheck_fails": None, "error": proc.stderr or proc.stdout}
        shutil.copy2(converted, workbook_path)

    wb_eval = openpyxl.load_workbook(workbook_path, data_only=True)
    try:
        ws_cc = wb_eval["Cross-Check"]
        raw_fails = ws_cc[fail_cell].value
        fails = int(raw_fails) if raw_fails is not None else None
        return {"status": "RECALCULATED", "crosscheck_fails": fails}
    finally:
        wb_eval.close()


def update_workbook_recommendations(
    *,
    workbook_path: Path,
    validated: dict[str, Any],
    engine_state: dict[str, Any],
) -> dict[str, Any]:
    """Populate Executive Summary Section 6 with validator-approved agent recommendations (V1-V11)."""
    if not workbook_path.is_file():
        return {"updated": False, "reason": "workbook_not_found"}

    accepted_notes = [n["note"] for n in validated.get("notes", []) if n.get("status") == "ACCEPTED" and n.get("note")]
    ceo_block = validated.get("ceo_summary", {})
    ceo_ok = ceo_block.get("status") == "ACCEPTED" and bool(ceo_block.get("text"))

    if not accepted_notes and not ceo_ok:
        return {"updated": False, "reason": "no_validated_agent_content_kept_engine_baseline"}

    parts: list[str] = []
    if ceo_ok:
        parts.append(f"Validated Agent Summary: {ceo_block['text']}")

    p1_recs: list[str] = []
    seen: set[str] = set()
    for note in accepted_notes:
        if note.get("priority") not in ("P1", "P2"):
            continue
        owner = note.get("owner", "")
        rec = str(note.get("recommendation", "")).strip()
        eid = note.get("exception_id", "")
        if not rec or rec.lower() in seen:
            continue
        seen.add(rec.lower())
        p1_recs.append(f"- [{note.get('priority')} | {eid} | {owner}] {rec}")
        if len(p1_recs) >= 4:
            break

    if p1_recs:
        parts.append("Top Validated Actions:\n" + "\n".join(p1_recs))
    parts.append("Status: DRAFT for human decision — nothing approved or released.")
    final_text = "\n".join(parts)

    wb = openpyxl.load_workbook(workbook_path, data_only=False)
    try:
        if "Executive Summary" not in wb.sheetnames:
            return {"updated": False, "reason": "missing_executive_summary"}
        ws = wb["Executive Summary"]
        target_row = None
        for r in range(1, ws.max_row + 1):
            val = ws.cell(r, 1).value
            if isinstance(val, str) and val.startswith("6. Recommendations"):
                target_row = r + 1
                break
        if target_row is None:
            return {"updated": False, "reason": "section_6_not_found"}
        ws.cell(target_row, 1, final_text)
        _auto_fit_merged_textbox(ws, target_row, target_row + 4, final_text)
        wb.calculation.fullCalcOnLoad = True
        wb.save(workbook_path)
    finally:
        wb.close()

    recalc = _recalculate_and_crosscheck(workbook_path, "B2")
    return {"updated": True, "recalc": recalc}
