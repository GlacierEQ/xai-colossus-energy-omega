#!/usr/bin/env python3
"""Deterministic local policy for whole-circuit load-shed proposals."""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from typing import Literal, TypedDict
from uuid import UUID

POWER_STATE_SCHEMA = "glaciereq.energy.power-state.v1"
MODELED_EVIDENCE = "MODEL_INPUTS_NOT_FACILITY_TELEMETRY"
KW_PER_MW = 1000


class LoadShedInputError(ValueError):
    """An invalid or ambiguous load-shedding scenario."""


@dataclass
class Circuit:
    name: str
    mw: float
    priority: int
    protected: bool = False


class ShedAction(TypedDict):
    shed: str
    mw: float
    priority: int


class ShedResult(TypedDict):
    actions: list[ShedAction]
    requested_mw: float
    initial_mw: float
    freed_mw: float
    remaining_mw: float
    shortfall_mw: float
    excess_mw: float
    protected_mw: float
    met: bool
    strand: str


class ZoneProjection(TypedDict):
    zone_id: str
    draw_kw: float
    budget_kw: float
    listed_draw_kw: float
    unlisted_draw_kw: float
    required_reduction_kw: float
    proposed_reduction_kw: float
    projected_draw_kw: float
    remaining_shortfall_kw: float


class PowerStatePlan(TypedDict):
    schema: Literal["glaciereq.energy-omega.power-state-plan.v1"]
    evidence_state: str
    snapshot_id: str
    snapshot_timestamp: str
    zone: ZoneProjection
    plan: ShedResult


def _declared_power(value: object, field: str) -> Fraction:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise LoadShedInputError(f"{field} must be a non-negative finite number")
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite or value < 0:
        raise LoadShedInputError(f"{field} must be a non-negative finite number")
    return Fraction(str(value))


def _circuit_power(circuits: list[Circuit]) -> dict[str, Fraction]:
    power: dict[str, Fraction] = {}
    for circuit in circuits:
        if not isinstance(circuit, Circuit):
            raise LoadShedInputError("circuits must contain Circuit values")
        if not isinstance(circuit.name, str) or not circuit.name.strip():
            raise LoadShedInputError("circuit name must be a non-empty string")
        if circuit.name in power:
            raise LoadShedInputError(f"duplicate circuit: {circuit.name}")
        if type(circuit.priority) is not int or circuit.priority < 1:
            raise LoadShedInputError(f"circuit {circuit.name} priority must be a positive integer")
        if not isinstance(circuit.protected, bool):
            raise LoadShedInputError(f"circuit {circuit.name} protected must be a boolean")
        power[circuit.name] = _declared_power(circuit.mw, f"circuit {circuit.name} MW")
    return power


def shed(circuits: list[Circuit], need_mw: float) -> ShedResult:
    """Propose the shortest eligible priority prefix whose MW meets the target.

    Larger priority values shed first, then larger MW, then ascending name.
    Protected and zero-draw circuits are ineligible. Arithmetic uses exact
    fractions of the declared decimal MW values until final float reporting.
    """
    need = _declared_power(need_mw, "need_mw")
    power = _circuit_power(circuits)
    return _shed_from_loads(circuits, power, need)[0]


def _shed_from_loads(
    circuits: list[Circuit],
    power: dict[str, Fraction],
    need: Fraction,
) -> tuple[ShedResult, Fraction]:
    initial = sum(power.values(), Fraction())
    try:
        initial_mw = float(initial)
    except OverflowError:
        raise LoadShedInputError("total circuit MW exceeds the reporting range") from None

    protected = sum((power[c.name] for c in circuits if c.protected), Fraction())
    eligible = sorted(
        (c for c in circuits if not c.protected and power[c.name] > 0),
        key=lambda c: (-c.priority, -power[c.name], c.name),
    )

    freed = Fraction()
    actions: list[ShedAction] = []
    for circuit in eligible:
        if freed >= need:
            break
        load = power[circuit.name]
        actions.append({"shed": circuit.name, "mw": float(load), "priority": circuit.priority})
        freed += load

    result: ShedResult = {
        "actions": actions,
        "requested_mw": float(need),
        "initial_mw": initial_mw,
        "freed_mw": float(freed),
        "remaining_mw": float(initial - freed),
        "shortfall_mw": float(max(need - freed, Fraction())),
        "excess_mw": float(max(freed - need, Fraction())),
        "protected_mw": float(protected),
        "met": freed >= need,
        "strand": "omega",
    }

    return result, freed


def _timestamp(value: object) -> str:
    if isinstance(value, str):
        try:
            if datetime.fromisoformat(value).utcoffset() is not None:
                return value
        except ValueError:
            pass
    raise LoadShedInputError("snapshot timestamp must be an ISO 8601 datetime with timezone")


def _snapshot_id(value: object) -> str:
    if not isinstance(value, str):
        raise LoadShedInputError("snapshot_id must be a UUID")
    try:
        return str(UUID(value))
    except ValueError:
        raise LoadShedInputError("snapshot_id must be a UUID") from None


def _zone_loads(rows: object) -> dict[str, tuple[Fraction, Fraction]]:
    if not isinstance(rows, list):
        raise LoadShedInputError("PowerState zones must be an array")
    zones: dict[str, tuple[Fraction, Fraction]] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise LoadShedInputError("PowerState zone row must be an object")
        zone_id = row.get("zone_id")
        if not isinstance(zone_id, str) or not zone_id.strip():
            raise LoadShedInputError("zone_id must be a non-empty string")
        if zone_id in zones:
            raise LoadShedInputError(f"duplicate zone: {zone_id}")
        zones[zone_id] = (
            _declared_power(row.get("draw_kw"), f"{zone_id} draw_kw"),
            _declared_power(row.get("budget_kw"), f"{zone_id} budget_kw"),
        )
    return zones


def _parse_circuits(value: object) -> list[Circuit]:
    if not isinstance(value, list):
        raise LoadShedInputError("circuits must be a JSON array")
    try:
        return [Circuit(**entry) for entry in value]
    except TypeError as error:
        raise LoadShedInputError(f"invalid circuit: {error}") from None


def shed_from_power_state(snapshot: object, inventory: object) -> PowerStatePlan:
    """Project the modeled effect of shedding explicit circuits from one zone."""
    if not isinstance(snapshot, dict) or snapshot.get("schema") != POWER_STATE_SCHEMA:
        raise LoadShedInputError("unsupported PowerState schema")
    if snapshot.get("evidence_state") != MODELED_EVIDENCE:
        raise LoadShedInputError("PowerState must declare modeled evidence")
    snapshot_id = _snapshot_id(snapshot.get("snapshot_id"))
    timestamp = _timestamp(snapshot.get("timestamp"))
    _declared_power(snapshot.get("total_draw_kw"), "total_draw_kw")
    zones = _zone_loads(snapshot.get("zones"))

    if not isinstance(inventory, dict) or set(inventory) != {"snapshot_id", "zone_id", "circuits"}:
        raise LoadShedInputError("inventory must contain exactly snapshot_id, zone_id and circuits")
    if _snapshot_id(inventory["snapshot_id"]) != snapshot_id:
        raise LoadShedInputError("inventory snapshot_id does not match PowerState")
    zone_id = inventory["zone_id"]
    if not isinstance(zone_id, str) or zone_id not in zones:
        raise LoadShedInputError(f"zone_id is absent from PowerState: {zone_id!r}")

    circuits = _parse_circuits(inventory["circuits"])
    power = _circuit_power(circuits)
    draw, budget = zones[zone_id]
    listed_kw = sum(power.values(), Fraction()) * KW_PER_MW
    if listed_kw > draw:
        raise LoadShedInputError(f"listed circuit draw exceeds zone draw for {zone_id}")
    required_kw = max(draw - budget, Fraction())
    plan, freed_mw = _shed_from_loads(circuits, power, required_kw / KW_PER_MW)
    freed_kw = freed_mw * KW_PER_MW
    projected_kw = draw - freed_kw
    return {
        "schema": "glaciereq.energy-omega.power-state-plan.v1",
        "evidence_state": MODELED_EVIDENCE,
        "snapshot_id": snapshot_id,
        "snapshot_timestamp": timestamp,
        "zone": {
            "zone_id": zone_id,
            "draw_kw": float(draw),
            "budget_kw": float(budget),
            "listed_draw_kw": float(listed_kw),
            "unlisted_draw_kw": float(draw - listed_kw),
            "required_reduction_kw": float(required_kw),
            "proposed_reduction_kw": float(freed_kw),
            "projected_draw_kw": float(projected_kw),
            "remaining_shortfall_kw": float(max(projected_kw - budget, Fraction())),
        },
        "plan": plan,
    }


def _unique_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise LoadShedInputError(f"duplicate JSON field: {key}")
        result[key] = value
    return result


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Propose local load shedding from a JSON scenario."
    )
    parser.add_argument("scenario", type=Path, nargs="?", help="JSON file path. Defaults to stdin.")
    parser.add_argument(
        "--power-state",
        type=Path,
        help="Versioned Energy snapshot for a zone circuit inventory.",
    )
    args = parser.parse_args()
    try:
        raw = args.scenario.read_text(encoding="utf-8") if args.scenario else sys.stdin.read()
        scenario = json.loads(raw, object_pairs_hook=_unique_json_object)
        result: ShedResult | PowerStatePlan
        if args.power_state:
            snapshot = json.loads(
                args.power_state.read_text(encoding="utf-8"),
                object_pairs_hook=_unique_json_object,
            )
            result = shed_from_power_state(snapshot, scenario)
        else:
            if not isinstance(scenario, dict) or set(scenario) != {"circuits", "need_mw"}:
                raise LoadShedInputError("scenario must contain exactly circuits and need_mw")
            result = shed(_parse_circuits(scenario["circuits"]), scenario["need_mw"])
    except (OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main()
