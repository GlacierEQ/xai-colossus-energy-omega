from __future__ import annotations

import json
import subprocess
import sys
import unittest
from itertools import permutations, product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from load_shed import Circuit, LoadShedInputError, shed  # noqa: E402


class LoadShedTests(unittest.TestCase):
    def test_sheds_low_priority_first(self) -> None:
        result = shed([Circuit("crit", 10, 1), Circuit("batch", 5, 9)], 4)
        self.assertEqual(result["actions"][0]["shed"], "batch")
        self.assertEqual(result["excess_mw"], 1.0)
        self.assertTrue(result["met"])
        self.assertEqual(result["strand"], "omega")

    def test_decimal_boundary_does_not_shed_critical_load(self) -> None:
        result = shed(
            [Circuit("small", 0.1, 9), Circuit("batch", 0.7, 8), Circuit("critical", 3, 1)],
            0.8,
        )
        self.assertEqual([action["shed"] for action in result["actions"]], ["small", "batch"])
        self.assertTrue(result["met"])
        self.assertEqual(result["freed_mw"], 0.8)
        self.assertEqual(result["remaining_mw"], 3.0)

    def test_reports_sub_kilowatt_shortfall(self) -> None:
        result = shed([Circuit("tiny", 0.0004, 5)], 0.0005)
        self.assertFalse(result["met"])
        self.assertEqual(result["freed_mw"], 0.0004)
        self.assertEqual(result["shortfall_mw"], 0.0001)

    def test_rejects_ambiguous_or_invalid_inputs(self) -> None:
        cases = (
            ([Circuit("same", 4, 6), Circuit("same", 4, 5)], 5, "duplicate circuit"),
            ([Circuit(" ", 1, 5)], 2, "circuit name"),
            ([Circuit("bad", -1, 5)], 2, "circuit bad MW"),
            ([Circuit("bad", float("nan"), 5)], 2, "circuit bad MW"),
            ([Circuit("bad", True, 5)], 2, "circuit bad MW"),
            ([Circuit("bad", 1, False)], 2, "priority"),
            ([Circuit("bad", 1, 0)], 2, "priority"),
            ([Circuit("bad", 1, 5, protected="false")], 2, "protected"),
            ([], float("inf"), "need_mw"),
            ([], -0.1, "need_mw"),
            ([Circuit("a", 1e308, 1), Circuit("b", 1e308, 1)], 1, "total circuit MW"),
        )
        for circuits, need, message in cases:
            with self.subTest(message=message):
                with self.assertRaisesRegex(LoadShedInputError, message):
                    shed(circuits, need)

    def test_protected_loads_stay_on_when_target_is_unreachable(self) -> None:
        result = shed(
            [
                Circuit("never-shed", 10, 9, protected=True),
                Circuit("batch", 2, 2),
                Circuit("zero", 0, 10),
            ],
            3,
        )
        self.assertEqual(result["actions"], [{"shed": "batch", "mw": 2.0, "priority": 2}])
        self.assertFalse(result["met"])
        self.assertEqual(result["shortfall_mw"], 1.0)
        self.assertEqual(result["remaining_mw"], 10.0)
        self.assertEqual(result["protected_mw"], 10.0)

    def test_exhaustive_decimal_balance_and_policy_prefix(self) -> None:
        # Oracle works in integer tenths of a MW with a known policy order.
        for large, tied, critical, target, protect in product(
            (4, 7), range(4), range(4), range(16), (False, True)
        ):
            candidates = [("large", large), ("a", tied), ("b", tied), ("critical", critical)]
            eligible = [
                (name, demand)
                for name, demand in candidates
                if demand and not (name == "large" and protect)
            ]
            prefixes = [eligible[:i] for i in range(len(eligible) + 1)]
            expected = next(
                (prefix for prefix in prefixes if sum(d for _, d in prefix) >= target),
                eligible,
            )
            circuits = [
                Circuit(
                    name,
                    demand / 10,
                    1 if name == "critical" else 5,
                    protected=(name == "large" and protect),
                )
                for name, demand in reversed(candidates)
            ]
            result = shed(circuits, target / 10)
            freed = sum(demand for _, demand in expected)
            total = large + 2 * tied + critical
            self.assertEqual(
                [action["shed"] for action in result["actions"]], [name for name, _ in expected]
            )
            self.assertEqual(result["initial_mw"], total / 10)
            self.assertEqual(result["freed_mw"], freed / 10)
            self.assertEqual(result["remaining_mw"], (total - freed) / 10)
            self.assertEqual(result["shortfall_mw"], max(0, target - freed) / 10)
            self.assertEqual(result["excess_mw"], max(0, freed - target) / 10)
            self.assertEqual(result["met"], freed >= target)

    def test_exact_priority_ties_are_permutation_invariant(self) -> None:
        circuits = [Circuit("b", 5, 2), Circuit("a", 5, 2), Circuit("c", 6, 2)]
        for permutation in permutations(circuits):
            result = shed(list(permutation), 8)
            self.assertEqual([a["shed"] for a in result["actions"]], ["c", "a"])

    def test_source_cli_accepts_scenarios_and_reports_input_errors(self) -> None:
        command = [sys.executable, str(ROOT / "src" / "load_shed.py")]
        success = subprocess.run(
            command,
            input='{"need_mw":1,"circuits":[{"name":"idle","mw":2,"priority":5}]}',
            text=True,
            capture_output=True,
            check=True,
        )
        self.assertEqual(json.loads(success.stdout)["excess_mw"], 1.0)
        invalid = subprocess.run(
            command,
            input='{"need_mw":false,"circuits":[]}',
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(invalid.returncode, 2)
        self.assertIn("need_mw", invalid.stderr)
        self.assertEqual(invalid.stdout, "")
        duplicate = subprocess.run(
            command,
            input='{"need_mw":1,"circuits":[{"name":"critical","mw":2,"priority":5,"protected":true,"protected":false}]}',
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(duplicate.returncode, 2)
        self.assertIn("duplicate JSON field: protected", duplicate.stderr)
        self.assertEqual(duplicate.stdout, "")


if __name__ == "__main__":
    unittest.main()
