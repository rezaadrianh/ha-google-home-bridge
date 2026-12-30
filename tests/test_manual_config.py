"""Verify minimal edits, preservation and rollback for manual Google setup."""

import importlib.util
import json
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
import unittest

import yaml

path = Path(__file__).resolve().parents[1] / "custom_components/ha_google_home_bridge/manual_config.py"
spec = importlib.util.spec_from_file_location("bridge_manual_config", path)
manual = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = manual
spec.loader.exec_module(manual)


def read_yaml(path):
    """Exercise same-directory includes with the pure YAML editor."""
    class Loader(yaml.SafeLoader):
        pass

    Loader.add_constructor("!include", lambda loader, node: read_yaml(path.parent / loader.construct_scalar(node)))
    return yaml.load(path.read_text(encoding="utf-8"), Loader=Loader)


class ManualConfigTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.config = self.root / "configuration.yaml"

    def test_new_project_creates_separate_key_and_exposes_only_proxy(self):
        prior = "# Existing HA settings\ndefault_config:\n"
        self.config.write_text(prior, encoding="utf-8")
        project = "fixture-project-012"
        key = {
            "type": "service_account", "project_id": project,
            "client_email": f"fixture@{project}.iam.gserviceaccount.com",
            "private_key": "-----BEGIN PRIVATE KEY-----\nfixture\n-----END PRIVATE KEY-----\n",
        }
        edit = manual.prepare(self.root, read_yaml, "switch.desklamp_bridge", project=project, key=key)
        backup = manual.apply(self.root, edit, read_yaml, lambda _: None)
        self.assertEqual((self.root / backup).read_text(encoding="utf-8"), prior)
        self.assertTrue(self.config.read_text(encoding="utf-8").startswith(prior))
        self.assertNotIn("PRIVATE KEY", self.config.read_text(encoding="utf-8"))
        credentials = self.root / manual.KEY_FILE
        self.assertEqual(json.loads(credentials.read_text(encoding="utf-8"))["client_email"], key["client_email"])
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(credentials.stat().st_mode), 0o600)
        google = read_yaml(self.config)["google_assistant"]
        self.assertTrue(google["report_state"])
        self.assertFalse(google["expose_by_default"])
        self.assertEqual(google["entity_config"], {"switch.desklamp_bridge": {"expose": True}})

    def test_existing_direct_section_preserves_comments_and_entities(self):
        prior = (
            "google_assistant:\n"
            "  project_id: existing-project\n"
            "  entity_config:\n"
            "    switch.desklamp_bridge:\n"
            "      name: Desk light\n"
            "      expose: false # preserve comment\n"
            "    switch.old:\n"
            "      expose: true\n"
            "light: []\n"
        )
        self.config.write_text(prior, encoding="utf-8")
        edit = manual.prepare(self.root, read_yaml, "switch.desklamp_bridge")
        manual.apply(self.root, edit, read_yaml, lambda _: None)
        self.assertEqual(self.config.read_text(encoding="utf-8"), prior.replace("false", "true"))
        self.assertFalse((self.root / manual.KEY_FILE).exists())

    def test_updates_dedicated_included_entity_file(self):
        root = "google_assistant: !include google.yaml\n"
        google = "project_id: existing-project\nentity_config: !include entities.yaml\n"
        self.config.write_text(root, encoding="utf-8")
        (self.root / "google.yaml").write_text(google, encoding="utf-8")
        (self.root / "entities.yaml").write_text("switch.old:\n  expose: true\n", encoding="utf-8")
        edit = manual.prepare(self.root, read_yaml, "switch.desklamp_bridge")
        self.assertEqual(edit.path, self.root / "entities.yaml")
        manual.apply(self.root, edit, read_yaml, lambda _: None)
        self.assertEqual(self.config.read_text(encoding="utf-8"), root)
        self.assertEqual((self.root / "google.yaml").read_text(encoding="utf-8"), google)
        self.assertEqual(read_yaml(self.config)["google_assistant"]["entity_config"], {
            "switch.old": {"expose": True}, "switch.desklamp_bridge": {"expose": True},
        })

    def test_conflict_does_not_replace_changed_file(self):
        self.config.write_text("google_assistant:\n  project_id: existing-project\n", encoding="utf-8")
        edit = manual.prepare(self.root, read_yaml, "switch.desklamp_bridge")
        newer = self.config.read_text(encoding="utf-8") + "# A concurrent edit\n"
        self.config.write_text(newer, encoding="utf-8")
        with self.assertRaisesRegex(manual.ManualConfigError, "changed during"):
            manual.apply(self.root, edit, read_yaml, lambda _: None)
        self.assertEqual(self.config.read_text(encoding="utf-8"), newer)

    def test_bulk_exposure_updates_only_selected_entities(self):
        prior = (
            "# Keep this comment\ngoogle_assistant:\n  project_id: existing-project\n"
            "  entity_config:\n    light.desk:\n      expose: true\n"
            "    fan.room:\n      expose: true\n    switch.other:\n      expose: true\n"
        )
        self.config.write_text(prior, encoding="utf-8")
        edit = manual.prepare(self.root, read_yaml, ["light.desk", "fan.room", "sensor.temp"], expose=False)
        manual.apply(self.root, edit, read_yaml, lambda _: None)
        result = read_yaml(self.config)["google_assistant"]["entity_config"]
        self.assertEqual(result, {
            "light.desk": {"expose": False}, "fan.room": {"expose": False},
            "sensor.temp": {"expose": False}, "switch.other": {"expose": True},
        })

    def test_packages_and_duplicate_keys_are_left_alone(self):
        for text in (
            "homeassistant:\n  packages:\n    sample:\n      google_assistant: {}\n",
            "google_assistant:\n  project_id: old\n  project_id: new\n",
        ):
            with self.subTest(text=text):
                self.config.write_text(text, encoding="utf-8")
                with self.assertRaises(manual.ManualConfigError):
                    manual.prepare(self.root, read_yaml, "switch.desklamp_bridge")
                self.assertEqual(self.config.read_text(encoding="utf-8"), text)
