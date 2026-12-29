"""Unit tests for composite power feedback."""
import importlib.util
from pathlib import Path
import unittest

path = Path(__file__).resolve().parents[1] / "custom_components/ha_google_home_bridge/state.py"
spec = importlib.util.spec_from_file_location("bridge_state", path)
state = importlib.util.module_from_spec(spec)
spec.loader.exec_module(state)


class CompositeStateTests(unittest.TestCase):
    def test_all(self):
        self.assertTrue(state.aggregate_power(["on", "on"], "all"))
        self.assertFalse(state.aggregate_power(["on", "off"], "all"))

    def test_any(self):
        self.assertTrue(state.aggregate_power(["off", "on"], "any"))
        self.assertFalse(state.aggregate_power(["off", "off"], "any"))

    def test_missing_feedback(self):
        for unknown in (None, "unknown", "unavailable", "playing"):
            for mode in ("any", "all"):
                with self.subTest(unknown=unknown, mode=mode):
                    self.assertIsNone(state.aggregate_power(["on", unknown], mode))
        self.assertIsNone(state.aggregate_power([], "all"))
