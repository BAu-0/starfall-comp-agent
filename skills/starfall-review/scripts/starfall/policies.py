"""Candidate policy and operating controls configuration loaders."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
import yaml

from . import StopError

REQUIRED_POLICY_TOP_KEYS = ("policy_version", "approved_by", "policies")

CANONICAL_POLICIES: dict[str, tuple[str, ...]] = {
    "P1_leaver_eligibility": ("HOLD", "PAY_PRORATED", "FORFEIT"),
    "P2_proration_method": ("DAILY", "MONTHLY", "NONE"),
    "P3_pending_in_forecast": ("INCLUDE_PROVISIONAL", "EXCLUDE"),
    "P4_range_guardrail": ("CLAMP", "FLAG_ONLY"),
    "P6_equity_annualization": ("PLAN_YEAR_VESTING", "GRANT_VALUE_OVER_YEARS"),
}

ALLOWED_CONTROLS_KEYS = (
    "controls_version",
    "market_mapping",
    "worker_type_default",
    "owners",
    "review_thresholds",
    "agent",
    "measurement",
)


@dataclass(frozen=True)
class PolicyConfig:
    policy_version: str
    approved_by: str
    values: dict[str, str]
    metadata: dict[str, dict[str, Any]]

    def get(self, key: str) -> str:
        return self.values[key]


def load_policies(policies_path: Path | str) -> PolicyConfig:
    """Load and strictly validate config/policies.yaml."""
    path = Path(policies_path)
    if not path.is_file():
        raise StopError(
            f"STOP: invalid policy – safety controls are not configurable (file missing: {path})",
            code="STOP_INVALID_POLICY",
        )

    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise StopError(
            f"STOP: invalid policy – safety controls are not configurable (YAML error: {exc})",
            code="STOP_INVALID_POLICY",
        ) from exc

    if not isinstance(raw, dict):
        raise StopError(
            "STOP: invalid policy – safety controls are not configurable (expected mapping).",
            code="STOP_INVALID_POLICY",
        )

    unknown_top = sorted(set(raw.keys()) - set(REQUIRED_POLICY_TOP_KEYS))
    if unknown_top:
        raise StopError(
            f"STOP: invalid policy – safety controls are not configurable (unknown key: {', '.join(unknown_top)})",
            code="STOP_INVALID_POLICY",
            details={"unknown_keys": unknown_top},
        )

    missing_top = [k for k in REQUIRED_POLICY_TOP_KEYS if k not in raw]
    if missing_top:
        raise StopError(
            f"STOP: invalid policy – safety controls are not configurable (missing key: {', '.join(missing_top)})",
            code="STOP_INVALID_POLICY",
            details={"missing_keys": missing_top},
        )

    policies_block = raw.get("policies")
    if not isinstance(policies_block, dict):
        raise StopError(
            "STOP: invalid policy – safety controls are not configurable ('policies' must be a mapping).",
            code="STOP_INVALID_POLICY",
        )

    unknown_pol = sorted(set(policies_block.keys()) - set(CANONICAL_POLICIES.keys()))
    if unknown_pol:
        raise StopError(
            f"STOP: invalid policy – safety controls are not configurable (unknown policy: {', '.join(unknown_pol)})",
            code="STOP_INVALID_POLICY",
            details={"unknown_policies": unknown_pol},
        )

    missing_pol = [k for k in CANONICAL_POLICIES if k not in policies_block]
    if missing_pol:
        raise StopError(
            f"STOP: invalid policy – safety controls are not configurable (missing policy: {', '.join(missing_pol)})",
            code="STOP_INVALID_POLICY",
            details={"missing_policies": missing_pol},
        )

    values: dict[str, str] = {}
    metadata: dict[str, dict[str, Any]] = {}
    for key, canonical_allowed in CANONICAL_POLICIES.items():
        entry = policies_block[key]
        if not isinstance(entry, dict) or "value" not in entry:
            raise StopError(
                f"STOP: invalid policy – safety controls are not configurable (malformed entry for {key}).",
                code="STOP_INVALID_POLICY",
            )
        val = str(entry["value"]).strip()
        declared_allowed = entry.get("allowed")
        if declared_allowed is not None:
            if not isinstance(declared_allowed, list) or any(
                str(x).strip() not in canonical_allowed for x in declared_allowed
            ):
                raise StopError(
                    f"STOP: invalid policy – safety controls are not configurable (invalid allowed list for {key}).",
                    code="STOP_INVALID_POLICY",
                )
        if val not in canonical_allowed:
            raise StopError(
                f"STOP: invalid policy – safety controls are not configurable ({key}='{val}' not in {list(canonical_allowed)}).",
                code="STOP_INVALID_POLICY",
                details={"policy": key, "value": val, "allowed": list(canonical_allowed)},
            )
        values[key] = val
        metadata[key] = {
            "value": val,
            "allowed": list(canonical_allowed),
            "owner": str(entry.get("owner", "")).strip(),
        }

    return PolicyConfig(
        policy_version=str(raw["policy_version"]).strip(),
        approved_by=str(raw["approved_by"]).strip(),
        values=values,
        metadata=metadata,
    )


def load_controls(controls_path: Path | str) -> dict[str, Any]:
    """Load and validate config/controls.yaml."""
    path = Path(controls_path)
    if not path.is_file():
        raise StopError(
            f"STOP: controls configuration file not found: {path}",
            code="STOP_CONTROLS_MISSING",
        )

    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise StopError(
            f"STOP: unable to parse controls configuration {path}: {exc}",
            code="STOP_CONTROLS_PARSE",
        ) from exc

    if not isinstance(raw, dict):
        raise StopError(
            f"STOP: invalid controls configuration in {path}: expected mapping.",
            code="STOP_CONTROLS_INVALID",
        )

    unknown = sorted(set(raw.keys()) - set(ALLOWED_CONTROLS_KEYS))
    if unknown:
        raise StopError(
            f"STOP: Unknown control key: {', '.join(unknown)}",
            code="STOP_UNKNOWN_CONTROL_KEY",
            details={"unknown_keys": unknown},
        )

    missing = [k for k in ALLOWED_CONTROLS_KEYS if k not in raw]
    if missing:
        raise StopError(
            f"STOP: missing required control key(s) in {path.name}: {', '.join(missing)}",
            code="STOP_MISSING_CONTROL_KEY",
            details={"missing_keys": missing},
        )

    if not isinstance(raw["market_mapping"], list) or not raw["market_mapping"]:
        raise StopError(
            "STOP: market_mapping in controls.yaml must be a non-empty list.",
            code="STOP_CONTROLS_INVALID",
        )
    for idx, entry in enumerate(raw["market_mapping"], start=1):
        if not isinstance(entry, dict) or not all(
            k in entry and str(entry[k]).strip() for k in ("country", "city", "market", "currency")
        ):
            raise StopError(
                f"STOP: invalid market_mapping entry #{idx} in controls.yaml.",
                code="STOP_CONTROLS_INVALID",
            )

    if not isinstance(raw["owners"], dict) or not raw["owners"]:
        raise StopError(
            "STOP: owners in controls.yaml must be a non-empty mapping.",
            code="STOP_CONTROLS_INVALID",
        )

    return raw
