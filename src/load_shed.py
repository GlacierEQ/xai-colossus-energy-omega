#!/usr/bin/env python3
"""Deterministic local policy for whole-circuit load-shed proposals."""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import TypedDict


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


def _power_mw(value: float, field: str) -> Fraction:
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
        power[circuit.name] = _power_mw(circuit.mw, f"circuit {circuit.name} MW")
    return power


def shed(circuits: list[Circuit], need_mw: float) -> ShedResult:
    """Propose the shortest eligible priority prefix whose MW meets the target.

    Larger priority values shed first, then larger MW, then ascending name.
    Protected and zero-draw circuits are ineligible. Arithmetic uses exact
    fractions of the declared decimal MW values until final float reporting.
    """
    need = _power_mw(need_mw, "need_mw")
    power = _circuit_power(circuits)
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

    return {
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
    args = parser.parse_args()
    try:
        raw = args.scenario.read_text(encoding="utf-8") if args.scenario else sys.stdin.read()
        scenario = json.loads(raw, object_pairs_hook=_unique_json_object)
        if not isinstance(scenario, dict) or set(scenario) != {"circuits", "need_mw"}:
            raise LoadShedInputError("scenario must contain exactly circuits and need_mw")
        if not isinstance(scenario["circuits"], list):
            raise LoadShedInputError("circuits must be a JSON array")
        result = shed([Circuit(**entry) for entry in scenario["circuits"]], scenario["need_mw"])
    except (OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main()
