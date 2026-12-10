#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from load_shed import Circuit, shed  # noqa: E402


def sha256_json(payload: object) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


ENERGY_EXPORT = """
import sys
sys.path.insert(0, sys.argv[1])
from power_budget_model import PowerBudgetConfig, PowerBudgetModel

model = PowerBudgetModel(PowerBudgetConfig(zone_budgets_mw={"A": 0.150, "B": 0.500, "C": 0.0}))
for rack, zone, draw in (
    ("idle", "A", 0.1), ("batch", "A", 0.7), ("inference", "A", 100.0),
    ("unlisted", "A", 50.0), ("other-zone", "B", 37.1),
    ("decimal-a", "C", 0.1), ("decimal-b", "C", 0.7),
):
    model.update_rack_power(rack, zone, draw)
model.export_power_state(sys.argv[2])
"""


def _verify_energy_exchange(checkout: Path) -> dict:
    cli = shutil.which("colossus-load-shed")
    if cli is None:
        raise SystemExit("Install colossus-load-shed on PATH to verify the Energy exchange")
    checkout = checkout.resolve(strict=True)
    revision = subprocess.check_output(
        ["git", "-C", str(checkout), "rev-parse", "HEAD"],
        text=True,
    ).strip()
    dirty = subprocess.check_output(
        ["git", "-C", str(checkout), "status", "--porcelain", "--untracked-files=no"],
        text=True,
    )
    if dirty:
        raise SystemExit("Energy checkout has tracked changes; use a pinned source revision")

    with TemporaryDirectory(
        prefix="power-state-", dir=ROOT / "artifacts" / "public-core"
    ) as folder:
        path = Path(folder) / "power_state.json"
        subprocess.run(
            [sys.executable, "-c", ENERGY_EXPORT, str(checkout / "src"), str(path)],
            cwd=folder,
            check=True,
        )
        snapshot_bytes = path.read_bytes()
        inventory = {
            "snapshot_id": json.loads(snapshot_bytes)["snapshot_id"],
            "zone_id": "ZONE-A",
            "circuits": [
                {"name": "idle", "mw": 0.0001, "priority": 9},
                {"name": "batch", "mw": 0.0007, "priority": 8},
                {"name": "inference", "mw": 0.1, "priority": 1, "protected": True},
            ],
        }
        projection = _run_installed_exchange(cli, path, inventory)
        decimal_inventory = {
            "snapshot_id": inventory["snapshot_id"],
            "zone_id": "ZONE-C",
            "circuits": [
                {"name": "decimal-a", "mw": 0.0001, "priority": 9},
                {"name": "decimal-b", "mw": 0.0007, "priority": 8},
            ],
        }
        decimal_case = _run_installed_exchange(cli, path, decimal_inventory)
    zone = projection["zone"]
    plan = projection["plan"]
    if (
        projection["snapshot_id"] != inventory["snapshot_id"]
        or zone["required_reduction_kw"] != 0.8
        or zone["projected_draw_kw"] != 150.0
        or zone["unlisted_draw_kw"] != 50.0
        or zone["remaining_shortfall_kw"] != 0.0
        or [entry["shed"] for entry in plan["actions"]] != ["idle", "batch"]
        or plan["protected_mw"] != 0.1
        or not plan["met"]
        or decimal_case["zone"]["draw_kw"] != 0.8
        or decimal_case["zone"]["projected_draw_kw"] != 0.0
        or not decimal_case["plan"]["met"]
    ):
        raise SystemExit("Installed Omega CLI did not preserve the Energy scenario power balance")
    return {
        "energy_revision": revision,
        "snapshot_sha256": hashlib.sha256(snapshot_bytes).hexdigest(),
        "result": projection,
        "decimal_boundary": decimal_case,
    }


def _run_installed_exchange(cli: str, path: Path, inventory: dict) -> dict:
    run = subprocess.run(
        [cli, "--power-state", str(path)],
        cwd=path.parent,
        input=json.dumps(inventory),
        text=True,
        capture_output=True,
        check=True,
    )
    return json.loads(run.stdout)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Verify the modeled Omega planner and write a receipt."
    )
    parser.add_argument(
        "--energy-checkout",
        type=Path,
        help="Run an additional exchange from Energy through the installed Omega CLI.",
    )
    args = parser.parse_args()
    out = ROOT / "artifacts" / "public-core"
    out.mkdir(parents=True, exist_ok=True)

    for test_path in ("tests/test_load_shed.py", "tests/test_power_state.py"):
        test = subprocess.run(
            [sys.executable, test_path],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        if test.returncode != 0:
            raise SystemExit(test.stderr or test.stdout or f"{test_path} failed")

    scenario = shed(
        [Circuit("critical", 10.0, 1), Circuit("batch", 5.0, 9), Circuit("idle", 2.0, 10)],
        6.0,
    )
    if not scenario["met"] or scenario["actions"][0]["shed"] != "idle":
        raise SystemExit("priority-aware modeled shedding drifted from the bounded scenario")

    receipt = {
        "schema": "glaciereq.energy-omega.public-proof.v1",
        "capability": "modeled_load_shed_policy",
        "evidence_level": "TEST",
        "scenario": scenario,
        "external_queries": 0,
        "external_actions": 0,
        "grid_telemetry": False,
        "hardware_actuation": False,
        "runtime_pairing_with_alpha": False,
        "test_returncode": 0,
    }
    if args.energy_checkout is not None:
        receipt["energy_exchange"] = _verify_energy_exchange(args.energy_checkout)
    receipt["receipt_sha256"] = sha256_json(receipt)
    (out / "verification.json").write_text(
        json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(receipt, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
