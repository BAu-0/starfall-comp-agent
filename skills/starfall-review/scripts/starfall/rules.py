"""Dynamic parser for compensation rules from files 03, 05, and 06."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
import re
from typing import Any

from . import StopError
from .io import LoadedData, normalize_blank, parse_date, parse_decimal, parse_percent

MARKET_PERCENTILE_COLUMNS = ("P25", "P50", "P60", "P75", "P90")
DECIMAL_ONE = Decimal("1")
DECIMAL_HUNDRED = Decimal("100")
WEIGHT_SUM_TOLERANCE = Decimal("0.0001")


@dataclass
class RuleRecord:
    name: str
    value: Any
    source_ref: str
    category: str
    note: str = ""


@dataclass
class ParsedRules:
    reporting_currency: str
    decision_horizon: int
    midpoint_pct: dict[str, str]
    range_factors: dict[str, tuple[Decimal, Decimal, Decimal]]
    rounding_increment: dict[str, Decimal]
    guardrail_min_pct: str
    guardrail_max_pct: str
    required_executive_output: str

    fx_per_reporting: dict[str, Decimal]
    envelopes: dict[str, Decimal]
    envelope_types: dict[str, str]
    scenario_cut: Decimal
    scenario_label: str
    tolerance_usd: Decimal

    plan_year_start: date
    plan_year_end: date
    bonus_weight_company: Decimal
    bonus_weight_team: Decimal
    bonus_weight_individual: Decimal
    bonus_min_factor: Decimal
    bonus_max_factor: Decimal
    bonus_approval_status: str

    milestone_weights_by_rule: dict[str, Decimal]
    milestone_rule_to_name: dict[str, str]
    milestone_name_to_weight: dict[str, Decimal]
    milestone_max_achievement: Decimal
    milestone_service_days: int
    milestone_active_required: bool

    bonus_target_by_level: dict[str, Decimal]
    milestone_target_by_level: dict[str, Decimal]

    company_factor: dict[str, Any]
    team_factors: dict[str, dict[str, Any]]
    individual_factors: dict[str, list[dict[str, Any]]]
    game_milestones: list[dict[str, Any]]
    milestones_by_team: dict[str, list[dict[str, Any]]]
    payroll_mapping: dict[tuple[str, str, str, str], dict[str, Any]]
    data_dictionary: list[dict[str, Any]]
    ai_controls: list[dict[str, Any]]

    rule_records: list[RuleRecord] = field(default_factory=list)
    warnings: list[dict[str, Any]] = field(default_factory=list)

    @property
    def valid_levels(self) -> set[str]:
        return set(self.bonus_target_by_level.keys())

    @property
    def valid_families(self) -> set[str]:
        return set(self.midpoint_pct.keys())

    def to_log_list(self) -> list[dict[str, Any]]:
        return [
            {
                "name": rec.name,
                "value": _serialize_rule_value(rec.value),
                "source_ref": rec.source_ref,
                "category": rec.category,
            }
            for rec in self.rule_records
        ]


def _serialize_rule_value(val: Any) -> Any:
    if isinstance(val, Decimal):
        return str(val)
    if isinstance(val, date):
        return val.isoformat()
    if isinstance(val, tuple):
        return [_serialize_rule_value(x) for x in val]
    if isinstance(val, dict):
        return {str(k): _serialize_rule_value(v) for k, v in val.items()}
    return val


def _word_set(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _expand_level_band(band_text: str, source_ref: str) -> list[str]:
    levels: list[str] = []
    parts = [p.strip() for p in re.split(r"\band\b", band_text, flags=re.IGNORECASE) if p.strip()]
    for part in parts:
        m = re.fullmatch(r"([A-Z])(\d+)\s*-\s*([A-Z])(\d+)", part)
        if m:
            p1, n1, p2, n2 = m.group(1), int(m.group(2)), m.group(3), int(m.group(4))
            if p1 != p2 or n2 < n1:
                raise StopError(
                    f"STOP: invalid level band '{part}' at {source_ref}.",
                    code="STOP_INVALID_RULE",
                )
            for num in range(n1, n2 + 1):
                levels.append(f"{p1}{num}")
        elif re.fullmatch(r"[A-Z]\d+", part):
            levels.append(part)
        else:
            raise StopError(
                f"STOP: unparseable level band '{part}' at {source_ref}.",
                code="STOP_INVALID_RULE",
            )
    return levels


def _parse_ceo_direction(
    rows: list[dict[str, Any]],
    filename: str,
    records: list[RuleRecord],
) -> dict[str, Any]:
    sheet = "CEO Direction"
    reporting_currency: str | None = None
    decision_horizon: int | None = None
    midpoint_pct: dict[str, str] = {}
    range_factors: dict[str, tuple[Decimal, Decimal, Decimal]] = {}
    rounding_increment: dict[str, Decimal] = {}
    guardrail_min_pct: str | None = None
    guardrail_max_pct: str | None = None
    required_executive_output: str | None = None

    for row in rows:
        label = normalize_blank(row.get("Direction"))
        req = normalize_blank(row.get("Requirement"))
        note = str(normalize_blank(row.get("Application Note")) or "")
        if label is None:
            continue
        label_str = str(label)
        req_str = "" if req is None else str(req)
        ref = f"{filename} › {sheet} › {label_str}"

        if label_str == "Reporting Currency":
            if not re.fullmatch(r"[A-Z]{3}", req_str):
                raise StopError(
                    f"STOP: invalid Reporting Currency '{req_str}' at {ref}.",
                    code="STOP_INVALID_RULE",
                )
            reporting_currency = req_str
            records.append(RuleRecord(label_str, reporting_currency, ref, "CEO Direction", note))

        elif label_str == "Decision Horizon":
            try:
                decision_horizon = int(Decimal(req_str))
            except Exception as exc:
                raise StopError(
                    f"STOP: invalid Decision Horizon '{req_str}' at {ref}.",
                    code="STOP_INVALID_RULE",
                ) from exc
            records.append(RuleRecord(label_str, decision_horizon, ref, "CEO Direction", note))

        elif label_str.startswith("Range Midpoint -"):
            family = label_str.split("-", 1)[1].strip()
            m = re.search(r"P(\d{2})", req_str)
            if not family or not m:
                raise StopError(
                    f"STOP: invalid Range Midpoint requirement '{req_str}' at {ref}.",
                    code="STOP_INVALID_RULE",
                )
            pct = f"P{m.group(1)}"
            if pct not in MARKET_PERCENTILE_COLUMNS:
                raise StopError(
                    f"STOP: midpoint percentile '{pct}' is not a valid market column at {ref}.",
                    code="STOP_INVALID_RULE",
                )
            midpoint_pct[family] = pct
            records.append(RuleRecord(label_str, pct, ref, "CEO Direction", note))

        elif label_str.endswith("Range Factors"):
            band_text = label_str[: -len("Range Factors")].strip()
            levels = _expand_level_band(band_text, ref)
            nums = re.findall(r"(\d+(?:\.\d+)?)\s*%", req_str)
            if len(nums) != 3:
                raise StopError(
                    f"STOP: expected 3 percentage factors in '{req_str}' at {ref}.",
                    code="STOP_INVALID_RULE",
                )
            factors = tuple(Decimal(n) / DECIMAL_HUNDRED for n in nums)
            for lvl in levels:
                if lvl in range_factors:
                    raise StopError(
                        f"STOP: level '{lvl}' defined in multiple Range Factors bands ({ref}).",
                        code="STOP_INVALID_RULE",
                    )
                range_factors[lvl] = (factors[0], factors[1], factors[2])
            records.append(RuleRecord(label_str, factors, ref, "CEO Direction", note))

        elif label_str.endswith("Rounding"):
            m = re.search(r"([A-Z]{3})\s*([\d,]+(?:\.\d+)?)", req_str)
            if not m:
                raise StopError(
                    f"STOP: unable to parse rounding increment '{req_str}' at {ref}.",
                    code="STOP_INVALID_RULE",
                )
            ccy = m.group(1)
            inc = Decimal(m.group(2).replace(",", ""))
            if inc <= 0:
                raise StopError(
                    f"STOP: rounding increment must be positive at {ref}.",
                    code="STOP_INVALID_RULE",
                )
            rounding_increment[ccy] = inc
            records.append(RuleRecord(label_str, {ccy: inc}, ref, "CEO Direction", note))

        elif label_str == "Minimum Guardrail":
            m = re.search(r"P(\d{2})", req_str)
            if not m or f"P{m.group(1)}" not in MARKET_PERCENTILE_COLUMNS:
                raise StopError(
                    f"STOP: invalid Minimum Guardrail '{req_str}' at {ref}.",
                    code="STOP_INVALID_RULE",
                )
            guardrail_min_pct = f"P{m.group(1)}"
            records.append(RuleRecord(label_str, guardrail_min_pct, ref, "CEO Direction", note))

        elif label_str == "Maximum Guardrail":
            m = re.search(r"P(\d{2})", req_str)
            if not m or f"P{m.group(1)}" not in MARKET_PERCENTILE_COLUMNS:
                raise StopError(
                    f"STOP: invalid Maximum Guardrail '{req_str}' at {ref}.",
                    code="STOP_INVALID_RULE",
                )
            guardrail_max_pct = f"P{m.group(1)}"
            records.append(RuleRecord(label_str, guardrail_max_pct, ref, "CEO Direction", note))

        elif label_str == "Required Executive Output":
            required_executive_output = req_str
            records.append(RuleRecord(label_str, required_executive_output, ref, "CEO Direction", note))

    missing: list[str] = []
    if reporting_currency is None:
        missing.append("Reporting Currency")
    if decision_horizon is None:
        missing.append("Decision Horizon")
    if not midpoint_pct:
        missing.append("Range Midpoint - <Family>")
    if not range_factors:
        missing.append("<band> Range Factors")
    if not rounding_increment:
        missing.append("<Region> Rounding")
    if guardrail_min_pct is None:
        missing.append("Minimum Guardrail")
    if guardrail_max_pct is None:
        missing.append("Maximum Guardrail")
    if required_executive_output is None:
        missing.append("Required Executive Output")
    if missing:
        raise StopError(
            f"STOP: missing required rule(s) in {filename} › {sheet}: {', '.join(missing)}.",
            code="STOP_MISSING_RULE",
            details={"sheet": sheet, "missing": missing},
        )

    return {
        "reporting_currency": reporting_currency,
        "decision_horizon": decision_horizon,
        "midpoint_pct": midpoint_pct,
        "range_factors": range_factors,
        "rounding_increment": rounding_increment,
        "guardrail_min_pct": guardrail_min_pct,
        "guardrail_max_pct": guardrail_max_pct,
        "required_executive_output": required_executive_output,
    }


def _parse_finance_guardrails(
    rows: list[dict[str, Any]],
    filename: str,
    reporting_currency: str,
    records: list[RuleRecord],
) -> dict[str, Any]:
    sheet = "Finance Guardrails"
    fx_per_reporting: dict[str, Decimal] = {}
    envelopes: dict[str, Decimal] = {}
    envelope_types: dict[str, str] = {}
    scenario_cut: Decimal | None = None
    scenario_label: str | None = None
    tolerance_usd: Decimal | None = None

    for row in rows:
        input_type = str(normalize_blank(row.get("Input Type")) or "")
        scope = str(normalize_blank(row.get("Scope")) or "")
        val_raw = row.get("Value")
        note = str(normalize_blank(row.get("Notes")) or "")
        if not input_type:
            continue
        ref = f"{filename} › {sheet} › {input_type}: {scope}"

        if input_type == "FX Rate":
            m = re.search(r"([A-Z]{3})\s+per\s+([A-Z]{3})", scope)
            dec, err = parse_decimal(val_raw)
            if not m or err or dec is None or dec <= 0:
                raise StopError(
                    f"STOP: invalid FX Rate rule '{scope}' = '{val_raw}' at {ref}.",
                    code="STOP_INVALID_RULE",
                )
            ccy, base_ccy = m.group(1), m.group(2)
            if base_ccy != reporting_currency:
                raise StopError(
                    f"STOP: FX Rate base currency '{base_ccy}' does not match reporting currency '{reporting_currency}' at {ref}.",
                    code="STOP_INVALID_RULE",
                )
            fx_per_reporting[ccy] = dec
            records.append(RuleRecord(f"FX Rate ({scope})", dec, ref, "Finance Guardrails", note))

        elif "Envelope" in input_type:
            dec, err = parse_decimal(val_raw)
            if not scope or err or dec is None or dec < 0:
                raise StopError(
                    f"STOP: invalid Envelope '{scope}' = '{val_raw}' at {ref}.",
                    code="STOP_INVALID_RULE",
                )
            envelopes[scope] = dec
            envelope_types[scope] = input_type
            records.append(RuleRecord(f"Envelope ({scope})", dec, ref, "Finance Guardrails", note))

        elif input_type == "Scenario":
            dec, err = parse_percent(val_raw)
            if err or dec is None or dec < 0 or dec > 1:
                raise StopError(
                    f"STOP: invalid Scenario value '{val_raw}' at {ref}.",
                    code="STOP_INVALID_RULE",
                )
            scenario_cut = dec
            scenario_label = scope or "Scenario"
            records.append(RuleRecord(f"Scenario ({scenario_label})", dec, ref, "Finance Guardrails", note))

        elif input_type == "Tolerance":
            dec, err = parse_decimal(val_raw)
            if err or dec is None or dec < 0:
                raise StopError(
                    f"STOP: invalid Tolerance value '{val_raw}' at {ref}.",
                    code="STOP_INVALID_RULE",
                )
            tolerance_usd = dec
            records.append(RuleRecord(f"Tolerance ({scope})", dec, ref, "Finance Guardrails", note))

    if reporting_currency not in fx_per_reporting or fx_per_reporting[reporting_currency] != DECIMAL_ONE:
        raise StopError(
            f"STOP: reporting currency '{reporting_currency}' must have FX rate 1.0 in {filename} › {sheet}.",
            code="STOP_INVALID_RULE",
        )

    missing: list[str] = []
    if "Global" not in envelopes:
        missing.append("Global Envelope")
    if scenario_cut is None:
        missing.append("Scenario")
    if tolerance_usd is None:
        missing.append("Tolerance")
    if missing:
        raise StopError(
            f"STOP: missing required rule(s) in {filename} › {sheet}: {', '.join(missing)}.",
            code="STOP_MISSING_RULE",
            details={"sheet": sheet, "missing": missing},
        )

    return {
        "fx_per_reporting": fx_per_reporting,
        "envelopes": envelopes,
        "envelope_types": envelope_types,
        "scenario_cut": scenario_cut,
        "scenario_label": scenario_label or "Scenario",
        "tolerance_usd": tolerance_usd,
    }


def _parse_plan_rules(
    rows: list[dict[str, Any]],
    filename: str,
    records: list[RuleRecord],
) -> dict[str, Any]:
    sheet = "Plan Rules"
    plan_year_start: date | None = None
    plan_year_end: date | None = None
    w_comp: Decimal | None = None
    w_team: Decimal | None = None
    w_indiv: Decimal | None = None
    min_fac: Decimal | None = None
    max_fac: Decimal | None = None
    approval_status: str | None = None
    ms_weights: dict[str, Decimal] = {}
    ms_max_ach: Decimal | None = None
    ms_service_days: int | None = None
    ms_active_req: bool | None = None
    bonus_targets: dict[str, Decimal] = {}
    ms_targets: dict[str, Decimal] = {}

    for row in rows:
        label = normalize_blank(row.get("Rule"))
        val_raw = row.get("Value")
        note = str(normalize_blank(row.get("Notes")) or "")
        if label is None:
            continue
        label_str = str(label)
        ref = f"{filename} › {sheet} › {label_str}"

        if label_str == "Plan Year Start":
            dt, err = parse_date(val_raw)
            if err or dt is None:
                raise StopError(f"STOP: invalid Plan Year Start '{val_raw}' at {ref}.", code="STOP_INVALID_RULE")
            plan_year_start = dt
            records.append(RuleRecord(label_str, dt, ref, "Plan Rules", note))

        elif label_str == "Plan Year End":
            dt, err = parse_date(val_raw)
            if err or dt is None:
                raise StopError(f"STOP: invalid Plan Year End '{val_raw}' at {ref}.", code="STOP_INVALID_RULE")
            plan_year_end = dt
            records.append(RuleRecord(label_str, dt, ref, "Plan Rules", note))

        elif label_str == "Annual Bonus Company Weight":
            dec, err = parse_percent(val_raw)
            if err or dec is None:
                raise StopError(f"STOP: invalid {label_str} '{val_raw}' at {ref}.", code="STOP_INVALID_RULE")
            w_comp = dec
            records.append(RuleRecord(label_str, dec, ref, "Plan Rules", note))

        elif label_str == "Annual Bonus Game-Team Weight":
            dec, err = parse_percent(val_raw)
            if err or dec is None:
                raise StopError(f"STOP: invalid {label_str} '{val_raw}' at {ref}.", code="STOP_INVALID_RULE")
            w_team = dec
            records.append(RuleRecord(label_str, dec, ref, "Plan Rules", note))

        elif label_str == "Annual Bonus Individual Weight":
            dec, err = parse_percent(val_raw)
            if err or dec is None:
                raise StopError(f"STOP: invalid {label_str} '{val_raw}' at {ref}.", code="STOP_INVALID_RULE")
            w_indiv = dec
            records.append(RuleRecord(label_str, dec, ref, "Plan Rules", note))

        elif label_str == "Annual Bonus Minimum Factor":
            dec, err = parse_decimal(val_raw)
            if err or dec is None:
                raise StopError(f"STOP: invalid {label_str} '{val_raw}' at {ref}.", code="STOP_INVALID_RULE")
            min_fac = dec
            records.append(RuleRecord(label_str, dec, ref, "Plan Rules", note))

        elif label_str == "Annual Bonus Maximum Factor":
            dec, err = parse_decimal(val_raw)
            if err or dec is None:
                raise StopError(f"STOP: invalid {label_str} '{val_raw}' at {ref}.", code="STOP_INVALID_RULE")
            max_fac = dec
            records.append(RuleRecord(label_str, dec, ref, "Plan Rules", note))

        elif label_str == "Annual Bonus Approval Status":
            txt = normalize_blank(val_raw)
            if txt is None:
                raise StopError(f"STOP: blank {label_str} at {ref}.", code="STOP_INVALID_RULE")
            approval_status = str(txt)
            records.append(RuleRecord(label_str, approval_status, ref, "Plan Rules", note))

        elif label_str == "Milestone Maximum Achievement":
            dec, err = parse_decimal(val_raw)
            if err or dec is None or dec <= 0:
                raise StopError(f"STOP: invalid {label_str} '{val_raw}' at {ref}.", code="STOP_INVALID_RULE")
            ms_max_ach = dec
            records.append(RuleRecord(label_str, dec, ref, "Plan Rules", note))

        elif label_str == "Milestone Service Requirement":
            dec, err = parse_decimal(val_raw)
            if err or dec is None or dec < 0:
                raise StopError(f"STOP: invalid {label_str} '{val_raw}' at {ref}.", code="STOP_INVALID_RULE")
            ms_service_days = int(dec)
            records.append(RuleRecord(label_str, ms_service_days, ref, "Plan Rules", note))

        elif label_str == "Milestone Active Employment Requirement":
            txt = str(normalize_blank(val_raw) or "").lower()
            if txt not in ("yes", "no", "true", "false"):
                raise StopError(f"STOP: invalid {label_str} '{val_raw}' at {ref}.", code="STOP_INVALID_RULE")
            ms_active_req = txt in ("yes", "true")
            records.append(RuleRecord(label_str, "Yes" if ms_active_req else "No", ref, "Plan Rules", note))

        elif label_str.startswith("Milestone ") and label_str.endswith(" Weight"):
            ms_key = label_str[len("Milestone ") : -len(" Weight")].strip()
            dec, err = parse_percent(val_raw)
            if not ms_key or err or dec is None or dec < 0:
                raise StopError(f"STOP: invalid milestone weight '{label_str}' = '{val_raw}' at {ref}.", code="STOP_INVALID_RULE")
            ms_weights[ms_key] = dec
            records.append(RuleRecord(label_str, dec, ref, "Plan Rules", note))

        elif label_str.startswith("Annual Bonus Target "):
            lvl = label_str[len("Annual Bonus Target ") :].strip()
            dec, err = parse_percent(val_raw)
            if not lvl or err or dec is None or dec < 0:
                raise StopError(f"STOP: invalid bonus target '{label_str}' = '{val_raw}' at {ref}.", code="STOP_INVALID_RULE")
            bonus_targets[lvl] = dec
            records.append(RuleRecord(label_str, dec, ref, "Plan Rules", note))

        elif label_str.startswith("Milestone Target "):
            lvl = label_str[len("Milestone Target ") :].strip()
            dec, err = parse_percent(val_raw)
            if not lvl or err or dec is None or dec < 0:
                raise StopError(f"STOP: invalid milestone target '{label_str}' = '{val_raw}' at {ref}.", code="STOP_INVALID_RULE")
            ms_targets[lvl] = dec
            records.append(RuleRecord(label_str, dec, ref, "Plan Rules", note))

    missing: list[str] = []
    required_scalars = [
        ("Plan Year Start", plan_year_start),
        ("Plan Year End", plan_year_end),
        ("Annual Bonus Company Weight", w_comp),
        ("Annual Bonus Game-Team Weight", w_team),
        ("Annual Bonus Individual Weight", w_indiv),
        ("Annual Bonus Minimum Factor", min_fac),
        ("Annual Bonus Maximum Factor", max_fac),
        ("Annual Bonus Approval Status", approval_status),
        ("Milestone Maximum Achievement", ms_max_ach),
        ("Milestone Service Requirement", ms_service_days),
        ("Milestone Active Employment Requirement", ms_active_req),
    ]
    for name, val in required_scalars:
        if val is None:
            missing.append(name)
    if not ms_weights:
        missing.append("Milestone <name> Weight")
    if not bonus_targets:
        missing.append("Annual Bonus Target <level>")
    if not ms_targets:
        missing.append("Milestone Target <level>")
    if missing:
        raise StopError(
            f"STOP: missing required rule(s) in {filename} › {sheet}: {', '.join(missing)}.",
            code="STOP_MISSING_RULE",
            details={"sheet": sheet, "missing": missing},
        )

    assert w_comp is not None and w_team is not None and w_indiv is not None
    if abs((w_comp + w_team + w_indiv) - DECIMAL_ONE) > WEIGHT_SUM_TOLERANCE:
        raise StopError(
            f"STOP: Annual Bonus weights must sum to 1.0 (got {w_comp + w_team + w_indiv}) in {filename} › {sheet}.",
            code="STOP_INVALID_RULE",
        )
    assert plan_year_start is not None and plan_year_end is not None
    if plan_year_end < plan_year_start:
        raise StopError(
            f"STOP: Plan Year End ({plan_year_end}) precedes Plan Year Start ({plan_year_start}).",
            code="STOP_INVALID_RULE",
        )

    return {
        "plan_year_start": plan_year_start,
        "plan_year_end": plan_year_end,
        "bonus_weight_company": w_comp,
        "bonus_weight_team": w_team,
        "bonus_weight_individual": w_indiv,
        "bonus_min_factor": min_fac,
        "bonus_max_factor": max_fac,
        "bonus_approval_status": approval_status,
        "milestone_weights_by_rule": ms_weights,
        "milestone_max_achievement": ms_max_ach,
        "milestone_service_days": ms_service_days,
        "milestone_active_required": ms_active_req,
        "bonus_target_by_level": bonus_targets,
        "milestone_target_by_level": ms_targets,
    }


def parse_rules(loaded: LoadedData) -> ParsedRules:
    """Parse all business rules dynamically from loaded source files."""
    records: list[RuleRecord] = []
    warnings: list[dict[str, Any]] = []

    controls_src = loaded.sources["controls"]
    incentives_src = loaded.sources["incentives"]
    payroll_src = loaded.sources["payroll"]

    ceo = _parse_ceo_direction(
        controls_src.tables["CEO Direction"],
        controls_src.filename,
        records,
    )
    fin = _parse_finance_guardrails(
        controls_src.tables["Finance Guardrails"],
        controls_src.filename,
        ceo["reporting_currency"],
        records,
    )
    plan = _parse_plan_rules(
        incentives_src.tables["Plan Rules"],
        incentives_src.filename,
        records,
    )

    if ceo["decision_horizon"] != plan["plan_year_start"].year:
        warnings.append(
            {
                "family": "XFD",
                "code": "XFD-HORIZON",
                "severity": "Warning",
                "source_file": controls_src.filename,
                "source_sheet": "CEO Direction",
                "detail": (
                    f"Decision Horizon ({ceo['decision_horizon']}) differs from "
                    f"Plan Year Start year ({plan['plan_year_start'].year})."
                ),
            }
        )

    # Parse Annual Bonus Factors.
    company_rows: list[dict[str, Any]] = []
    team_factors: dict[str, dict[str, Any]] = {}
    individual_factors: dict[str, list[dict[str, Any]]] = {}
    for row in incentives_src.tables["Annual Bonus Factors"]:
        ftype = str(normalize_blank(row.get("Factor Type")) or "")
        key = str(normalize_blank(row.get("Key")) or "")
        fac, err = parse_decimal(row.get("Factor"))
        eff_dt, _ = parse_date(row.get("Effective Date"))
        entry = {
            "factor_type": ftype,
            "key": key,
            "factor": fac,
            "factor_error": err,
            "effective_date": eff_dt,
            "result_version": str(normalize_blank(row.get("Result Version")) or ""),
            "approval_status": str(normalize_blank(row.get("Approval Status")) or ""),
            "source_row": row["_source_row"],
        }
        if ftype == "Company":
            company_rows.append(entry)
        elif ftype == "Game Team":
            team_factors[key] = entry
        elif ftype == "Individual":
            individual_factors.setdefault(key, []).append(entry)

    if len(company_rows) != 1 or company_rows[0]["factor"] is None:
        raise StopError(
            f"STOP: expected exactly one valid Company factor row in "
            f"{incentives_src.filename} › Annual Bonus Factors (found {len(company_rows)}).",
            code="STOP_INVALID_RULE",
        )

    # Parse Game Milestones and match Plan Rules weights by word-subset matching.
    raw_ms_rows = incentives_src.tables["Game Milestones"]
    game_milestones: list[dict[str, Any]] = []
    milestones_by_team: dict[str, list[dict[str, Any]]] = {}
    for row in raw_ms_rows:
        team = str(normalize_blank(row.get("Game Team")) or "")
        ms_name = str(normalize_blank(row.get("Milestone")) or "")
        wt, wt_err = parse_percent(row.get("Weight"))
        mdate, md_err = parse_date(row.get("Measurement Date"))
        mult, mult_err = parse_decimal(row.get("Achievement Multiplier"))
        entry = {
            "game_team": team,
            "milestone": ms_name,
            "sheet_weight": wt,
            "weight_error": wt_err,
            "measurement_date": mdate,
            "measurement_date_error": md_err,
            "multiplier": mult,
            "multiplier_error": mult_err,
            "approval_status": str(normalize_blank(row.get("Approval Status")) or ""),
            "result_version": str(normalize_blank(row.get("Result Version")) or ""),
            "source_row": row["_source_row"],
        }
        game_milestones.append(entry)
        milestones_by_team.setdefault(team, []).append(entry)

    milestone_rule_to_name: dict[str, str] = {}
    milestone_name_to_weight: dict[str, Decimal] = {}
    for team, team_ms_list in milestones_by_team.items():
        for rule_ms_key, rule_weight in plan["milestone_weights_by_rule"].items():
            rule_words = _word_set(rule_ms_key)
            matches = [
                m for m in team_ms_list if rule_words.issubset(_word_set(m["milestone"]))
            ]
            if len(matches) != 1:
                raise StopError(
                    f"STOP: Plan Rules weight 'Milestone {rule_ms_key} Weight' matched "
                    f"{len(matches)} milestone(s) for team '{team}' (expected 1).",
                    code="STOP_MILESTONE_MATCH",
                )
            matched_ms = matches[0]
            matched_ms["rule_weight"] = rule_weight
            matched_ms["rule_weight_label"] = f"Milestone {rule_ms_key} Weight"
            milestone_rule_to_name[rule_ms_key] = matched_ms["milestone"]
            milestone_name_to_weight[matched_ms["milestone"]] = rule_weight

    # Ensure every milestone row got matched to a Plan Rules weight.
    for entry in game_milestones:
        if "rule_weight" not in entry:
            raise StopError(
                f"STOP: Game Milestone '{entry['milestone']}' for team '{entry['game_team']}' "
                f"has no matching weight in Plan Rules.",
                code="STOP_MILESTONE_MATCH",
            )

    # Parse Payroll Mapping.
    payroll_mapping: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for row in payroll_src.tables["Payroll Mapping"]:
        country = str(normalize_blank(row.get("Country")) or "")
        wtype = str(normalize_blank(row.get("Worker Type")) or "")
        freq = str(normalize_blank(row.get("Pay Frequency")) or "")
        pcode = str(normalize_blank(row.get("Payment Code")) or "")
        cutoff, _ = parse_date(row.get("Cutoff Date"))
        paydate, _ = parse_date(row.get("Payment Date"))
        payroll_mapping[(country, wtype, freq, pcode)] = {
            "country": country,
            "worker_type": wtype,
            "pay_frequency": freq,
            "payroll_period": str(normalize_blank(row.get("Payroll Period")) or ""),
            "cutoff_date": cutoff,
            "payment_date": paydate,
            "payment_currency": str(normalize_blank(row.get("Payment Currency")) or ""),
            "payment_code": pcode,
            "required_approval": str(normalize_blank(row.get("Required Approval")) or ""),
            "file_status_field": str(normalize_blank(row.get("File Status Field")) or ""),
            "source_row": row["_source_row"],
        }

    return ParsedRules(
        reporting_currency=ceo["reporting_currency"],
        decision_horizon=ceo["decision_horizon"],
        midpoint_pct=ceo["midpoint_pct"],
        range_factors=ceo["range_factors"],
        rounding_increment=ceo["rounding_increment"],
        guardrail_min_pct=ceo["guardrail_min_pct"],
        guardrail_max_pct=ceo["guardrail_max_pct"],
        required_executive_output=ceo["required_executive_output"],
        fx_per_reporting=fin["fx_per_reporting"],
        envelopes=fin["envelopes"],
        envelope_types=fin["envelope_types"],
        scenario_cut=fin["scenario_cut"],
        scenario_label=fin["scenario_label"],
        tolerance_usd=fin["tolerance_usd"],
        plan_year_start=plan["plan_year_start"],
        plan_year_end=plan["plan_year_end"],
        bonus_weight_company=plan["bonus_weight_company"],
        bonus_weight_team=plan["bonus_weight_team"],
        bonus_weight_individual=plan["bonus_weight_individual"],
        bonus_min_factor=plan["bonus_min_factor"],
        bonus_max_factor=plan["bonus_max_factor"],
        bonus_approval_status=plan["bonus_approval_status"],
        milestone_weights_by_rule=plan["milestone_weights_by_rule"],
        milestone_rule_to_name=milestone_rule_to_name,
        milestone_name_to_weight=milestone_name_to_weight,
        milestone_max_achievement=plan["milestone_max_achievement"],
        milestone_service_days=plan["milestone_service_days"],
        milestone_active_required=plan["milestone_active_required"],
        bonus_target_by_level=plan["bonus_target_by_level"],
        milestone_target_by_level=plan["milestone_target_by_level"],
        company_factor=company_rows[0],
        team_factors=team_factors,
        individual_factors=individual_factors,
        game_milestones=game_milestones,
        milestones_by_team=milestones_by_team,
        payroll_mapping=payroll_mapping,
        data_dictionary=list(controls_src.tables["Data Dictionary"]),
        ai_controls=list(controls_src.tables.get("AI Controls", [])),
        rule_records=records,
        warnings=warnings,
    )
