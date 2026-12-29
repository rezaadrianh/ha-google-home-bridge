"""Test independent advanced command and feedback parsing."""
import importlib.util
import json
from pathlib import Path
import unittest

path = Path(__file__).resolve().parents[1] / "custom_components/ha_google_home_bridge/mapping.py"
spec = importlib.util.spec_from_file_location("bridge_mapping", path)
mapping = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mapping)


class MappingTests(unittest.TestCase):
    def test_independent_cover_control_and_feedback(self):
        commands, feedback = mapping.parse(
            "cover", '{"open_cover":"cover.east","close_cover":"cover.west"}',
            '{"current_position":"input_number.shade_position","state":"sensor.shade:position_state"}',
        )
        self.assertEqual(commands["close_cover"], "cover.west")
        self.assertEqual(feedback["state"], {"entity_id": "sensor.shade", "attribute": "position_state"})
        self.assertEqual(mapping.feedback_value("current_position", "42"), 42)

    def test_invalid_targets_and_parameters(self):
        with self.assertRaises(ValueError):
            mapping.parse("cover", '{"open_cover":"lock.door"}', "")
        with self.assertRaises(ValueError):
            mapping.parse("climate", "", '{"not_a_field":"sensor.room"}')
        self.assertTrue(mapping.valid_arguments("climate", "set_temperature", {"temperature": 23}))
        self.assertFalse(mapping.valid_arguments("climate", "set_temperature", {"target_temp_low": 20}))
        self.assertFalse(mapping.valid_arguments("cover", "set_cover_position", {"position": -1}))
        self.assertFalse(mapping.valid_arguments("select", "select_option", {"option": 1}))

    def test_feedback_types(self):
        self.assertFalse(mapping.feedback_value("is_volume_muted", "off"))
        self.assertTrue(mapping.feedback_value("is_volume_muted", True))
        for value in ("unknown", "Infinity", 101):
            with self.subTest(value=value), self.assertRaises(ValueError):
                mapping.feedback_value("current_position", value)

    def test_scaling_and_enum_maps(self):
        _, feedback = mapping.parse(
            "cover", "",
            '{"current_position":{"source":"sensor.position","scale":100},'
            '"state":{"source":"sensor.status","map":{"down":"closed","up":"open"}}}',
        )
        self.assertEqual(mapping.transform_feedback("current_position", feedback["current_position"], "0.5"), 50)
        self.assertEqual(mapping.transform_feedback("state", feedback["state"], "down"), "closed")
        with self.assertRaises(ValueError):
            mapping.transform_feedback("state", feedback["state"], "unknown_mode")

    def test_numeric_mapping_rejects_invalid_values(self):
        for value in (None, True, False, 10**500, 101, -1, "Infinity"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                mapping.parse("cover", "", json.dumps({
                    "current_position": {"source": "sensor.position", "map": {"down": value}},
                }))
        for value in (None, True, 10**500):
            with self.subTest(value=value), self.assertRaises(ValueError):
                mapping.transform_feedback("current_position", {"scale": 100}, value)
        self.assertFalse(mapping.valid_arguments("cover", "set_cover_position", {"position": 10**500}))
