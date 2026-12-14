"""Step 2 tests (T-RULES): dynamic rule extraction, rule variants, and missing label STOP."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
import openpyxl
import pytest

from starfall import StopError
from starfall.io import discover_sources, load_sources
from starfall.rules import parse_rules


def test_parse_rules_original(originals_dir: Path) -> None:
    loaded = load_sources(discover_sources(originals_dir))
    rules = parse_rules(loaded)

    assert rules.reporting_currency == "USD"
    assert rules.decision_horizon == 2027
    assert rules.midpoint_pct == {"Engineering": "P60", "Game Design": "P60", "Production": "P50"}
    assert rules.range_factors["P1"] == (Decimal("0.8"), Decimal("1"), Decimal("1.2"))
    assert rules.range_factors["P4"] == (Decimal("0.75"), Decimal("1"), Decimal("1.25"))
    assert rules.range_factors["M5"] == (Decimal("0.75"), Decimal("1"), Decimal("1.25"))
    assert rules.rounding_increment == {"USD": Decimal("1000"), "MXN": Decimal("10000")}
    assert rules.guardrail_min_pct == "P25"
    assert rules.guardrail_max_pct == "P90"

    assert rules.fx_per_reporting == {"MXN": Decimal("17.5"), "USD": Decimal("1.0")}
    assert rules.envelopes["Global"] == Decimal("620000")
    assert rules.scenario_cut == Decimal("0.1")
    assert rules.tolerance_usd == Decimal("1.0")

    assert rules.plan_year_start == date(2027, 1, 1)
    assert rules.plan_year_end == date(2027, 12, 31)
    assert rules.bonus_weight_company == Decimal("0.5")
    assert rules.bonus_weight_team == Decimal("0.3")
    assert rules.bonus_weight_individual == Decimal("0.2")
    assert rules.bonus_min_factor == Decimal("0")
    assert rules.bonus_max_factor == Decimal("1.5")
    assert rules.bonus_approval_status == "Approved"
    assert rules.milestone_max_achievement == Decimal("1.5")
    assert rules.milestone_service_days == 90
    assert rules.milestone_active_required is True
    assert rules.milestone_name_to_weight == {
        "Launch": Decimal("0.3"),
        "30-Day Player Retention": Decimal("0.3"),
        "90-Day Net Bookings": Decimal("0.4"),
    }
    assert len(rules.bonus_target_by_level) == 8
    assert len(rules.milestone_target_by_level) == 8
    assert len(rules.payroll_mapping) == 4
    assert all(rec.source_ref for rec in rules.rule_records)


def test_t_rules_variants_and_missing_label(temp_workspace: dict) -> None:
    """T-RULES: FX=18 and Production midpoint=P60 parsed dynamically; missing label -> STOP."""
    ctrl_path: Path = temp_workspace["data"] / "06_Starfall_CEO_Finance_and_AI_Controls.xlsx"

    # Modify FX to 18.0 and Production midpoint to P60.
    wb = openpyxl.load_workbook(ctrl_path)
    ws_ceo = wb["CEO Direction"]
    for row in ws_ceo.iter_rows(min_row=2):
        if row[0].value == "Range Midpoint - Production":
            row[1].value = "P60"
    ws_fin = wb["Finance Guardrails"]
    for row in ws_fin.iter_rows(min_row=2):
        if row[0].value == "FX Rate" and row[1].value == "MXN per USD":
            row[2].value = 18.0
    wb.save(ctrl_path)
    wb.close()

    rules = parse_rules(load_sources(discover_sources(temp_workspace["data"])))
    assert rules.fx_per_reporting["MXN"] == Decimal("18")
    assert rules.midpoint_pct["Production"] == "P60"

    # Remove Minimum Guardrail label -> STOP.
    wb2 = openpyxl.load_workbook(ctrl_path)
    ws_ceo2 = wb2["CEO Direction"]
    for r_idx in range(2, ws_ceo2.max_row + 1):
        if ws_ceo2.cell(r_idx, 1).value == "Minimum Guardrail":
            ws_ceo2.delete_rows(r_idx, 1)
            break
    wb2.save(ctrl_path)
    wb2.close()

    with pytest.raises(StopError) as excinfo:
        parse_rules(load_sources(discover_sources(temp_workspace["data"])))
    assert "Minimum Guardrail" in excinfo.value.message
