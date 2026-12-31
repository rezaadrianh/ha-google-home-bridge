"""Smoke tests for the bridge action policy without Home Assistant installed."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest

path = Path(__file__).resolve().parents[1] / "custom_components/ha_google_home_bridge/policy.py"
spec = importlib.util.spec_from_file_location("bridge_policy", path)
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)


def lookup(_entity_id):
    return SimpleNamespace(platform="hue")


class PolicyTests(unittest.TestCase):
    def test_tuya_is_supported_only_for_explicit_light_targets(self):
        def tuya(_):
            return SimpleNamespace(platform="tuya")

        actions = [
            {"action": service, "target": {"entity_id": ["light.desklamp"]}}
            for service in ("light.turn_on", "light.turn_off")
        ]
        self.assertTrue(policy.validate_sequence(actions, tuya))
        self.assertTrue(policy.validate_sequence([{
            **actions[0], "data": {"brightness": 128},
        }], tuya))
        self.assertFalse(policy.validate_sequence([
            {"action": "switch.turn_on", "target": {"entity_id": "switch.tuya_socket"}},
        ], tuya))
        self.assertFalse(policy.validate_sequence([
            {"action": "light.turn_on", "target": {"device_id": "desk"}},
        ], tuya))

    def check_light(self, data):
        return policy.validate_sequence(
            [{"action": "light.turn_on", "target": {"entity_id": "light.test"}, "data": data}],
            lookup,
        )

    def test_adjustments(self):
        self.assertTrue(self.check_light({"brightness": 125, "rgb_color": [255, 0, 0]}))
        self.assertFalse(self.check_light({"brightness": 256}))
        self.assertFalse(self.check_light({"rgb_color": [255, -1, 0]}))
        self.assertFalse(self.check_light({"brightness": float("nan")}))
        self.assertFalse(self.check_light({"brightness": "{{ value }}"}))

    def test_fan_bounds(self):
        command = {"action": "fan.set_percentage", "target": {"entity_id": "fan.test"}}
        self.assertTrue(policy.validate_sequence([{**command, "data": {"percentage": 100}}], lookup))
        self.assertFalse(policy.validate_sequence([{**command, "data": {"percentage": -1}}], lookup))

    def test_protected_and_dynamic_targets(self):
        self.assertFalse(policy.validate_sequence([{"action": "lock.unlock", "target": {"entity_id": "lock.test"}}], lookup))
        self.assertFalse(policy.validate_sequence([{"action": "light.turn_on", "target": {"area_id": "bedroom"}}], lookup))
        self.assertFalse(policy.validate_sequence([{"action": "switch.turn_on", "target": {"entity_id": "switch.template"}}], lambda _: SimpleNamespace(platform="template")))

    def test_condition_and_delay_are_bounded(self):
        condition = {"condition": "state", "entity_id": "binary_sensor.ready", "state": "on"}
        action = {"action": "light.turn_on", "target": {"entity_id": "light.test"}}
        self.assertTrue(policy.validate_sequence([{"if": condition, "then": [{"delay": 2}, action]}], lookup))
        self.assertFalse(policy.validate_sequence([{"if": condition, "then": [{"delay": 7}]}], lookup))
        self.assertFalse(policy.validate_sequence([{"if": condition, "then": [
            {"action": "lock.unlock", "target": {"entity_id": "lock.test"}}
        ]}], lookup))

    def test_native_seconds_delay_respects_shared_limits(self):
        self.assertTrue(policy.validate_sequence([{"delay": {"seconds": 5}}, {"delay": 5}], lookup))
        self.assertEqual(policy.sequence_issue([{"delay": {"seconds": 5}}] * 3, lookup), ("action_delay", (3,)))
        self.assertEqual(policy.sequence_issue([{"delay": {"seconds": "{{ 2 }}"}}], lookup), ("action_delay", (1,)))

    def test_review_identifies_the_step_inside_a_native_automation(self):
        trigger = {"action": "automation.trigger", "target": {"entity_id": "automation.gaming_time"},
                   "data": {"skip_condition": False}}
        steps = [{"delay": 1}, {"action": "light.turn_on", "target": {"device_id": "desk"}}]
        self.assertEqual(policy.sequence_issue([trigger], lookup, lambda _: steps),
                         ("action_target", (1, "automation.gaming_time", 2)))
        self.assertEqual(policy.sequence_issue([trigger], lookup, lambda _: None),
                         ("action_structure", (1, "automation.gaming_time")))
