from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from load_shed import LoadShedInputError, shed_from_power_state  # noqa: E402

SNAPSHOT_ID = "cafda266-a962-4daa-be39-64de2c43d6ca"


class PowerStateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.snapshot = {
            "schema": "glaciereq.energy.power-state.v1",
            "evidence_state": "MODEL_INPUTS_NOT_FACILITY_TELEMETRY",
            "snapshot_id": SNAPSHOT_ID,
            "timestamp": "2026-12-10T20:00:00Z",
            "total_draw_kw": 187.9,
            "zones": [
                {"zone_id": "ZONE-A", "draw_kw": 150.8, "budget_kw": 150},
                {"zone_id": "ZONE-B", "draw_kw": 37.1, "budget_kw": 500},
            ],
        }
        self.inventory = {
            "zone_id": "ZONE-A",
            "snapshot_id": SNAPSHOT_ID,
            "circuits": [
                {"name": "idle", "mw": 0.0001, "priority": 9},
                {"name": "batch", "mw": 0.0007, "priority": 8},
                {"name": "inference", "mw": 0.1, "priority": 1, "protected": True},
            ],
        }

    def test_cross_unit_decimal_balance_preserves_unlisted_draw(self) -> None:
        result = shed_from_power_state(self.snapshot, self.inventory)
        self.assertEqual(result["snapshot_id"], SNAPSHOT_ID)
        self.assertEqual(result["zone"]["draw_kw"], 150.8)
        self.assertEqual(result["zone"]["required_reduction_kw"], 0.8)
        self.assertEqual(result["zone"]["unlisted_draw_kw"], 50)
        self.assertEqual(result["zone"]["projected_draw_kw"], 150)
        self.assertEqual(result["zone"]["remaining_shortfall_kw"], 0)
        self.assertEqual([a["shed"] for a in result["plan"]["actions"]], ["idle", "batch"])
        self.assertEqual(result["plan"]["protected_mw"], 0.1)
        self.assertTrue(result["plan"]["met"])

    def test_unreachable_budget_uses_only_eligible_inventory(self) -> None:
        self.snapshot["zones"][0]["budget_kw"] = 0
        result = shed_from_power_state(self.snapshot, self.inventory)
        self.assertEqual(result["zone"]["remaining_shortfall_kw"], 150)
        self.assertEqual(result["zone"]["projected_draw_kw"], 150)
        self.assertEqual(result["plan"]["shortfall_mw"], 0.15)
        self.assertFalse(result["plan"]["met"])

    def test_a_zone_under_budget_has_no_actions(self) -> None:
        self.inventory["zone_id"] = "ZONE-B"
        self.inventory["circuits"] = []
        result = shed_from_power_state(self.snapshot, self.inventory)
        self.assertEqual(result["plan"]["actions"], [])
        self.assertEqual(result["zone"]["projected_draw_kw"], 37.1)
        self.assertTrue(result["plan"]["met"])

    def test_rejects_snapshot_and_inventory_mismatches(self) -> None:
        for invalid, message in (
            (dict(self.inventory, snapshot_id="old"), "snapshot_id"),
            (dict(self.inventory, zone_id="ZONE-C"), "ZONE-C"),
            (
                dict(self.inventory, circuits=[{"name": "over", "mw": 0.15081, "priority": 1}]),
                "exceeds zone draw",
            ),
        ):
            with self.subTest(message=message):
                with self.assertRaisesRegex(LoadShedInputError, message):
                    shed_from_power_state(self.snapshot, invalid)

    def test_validates_all_zone_rows_and_snapshot_identity(self) -> None:
        for field, value, message in (
            ("schema", "legacy", "schema"),
            ("evidence_state", "LIVE", "evidence"),
            ("snapshot_id", None, "snapshot_id"),
            ("timestamp", "2026-12-10T20:00:00", "timestamp"),
            ("total_draw_kw", float("nan"), "total_draw_kw"),
        ):
            with self.subTest(field=field):
                with self.assertRaisesRegex(LoadShedInputError, message):
                    shed_from_power_state(dict(self.snapshot, **{field: value}), self.inventory)
        invalid = copy.deepcopy(self.snapshot)
        invalid["zones"][1]["budget_kw"] = -100
        with self.assertRaisesRegex(LoadShedInputError, "budget_kw"):
            shed_from_power_state(invalid, self.inventory)
        invalid = copy.deepcopy(self.snapshot)
        invalid["zones"].append(invalid["zones"][0])
        with self.assertRaisesRegex(LoadShedInputError, "duplicate zone"):
            shed_from_power_state(invalid, self.inventory)

    def test_cli_accepts_snapshot_path_and_inventory_from_stdin(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "snapshot.json"
            path.write_text(json.dumps(self.snapshot), encoding="utf-8")
            run = subprocess.run(
                [sys.executable, str(ROOT / "src" / "load_shed.py"), "--power-state", str(path)],
                input=json.dumps(self.inventory),
                text=True,
                check=True,
                capture_output=True,
            )
            self.assertEqual(json.loads(run.stdout)["zone"]["projected_draw_kw"], 150)


if __name__ == "__main__":
    unittest.main()
