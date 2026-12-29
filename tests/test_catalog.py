"""Check the pinned protocol inventory kept with the implementation."""
import json
from pathlib import Path
import unittest


class CatalogTests(unittest.TestCase):
    def test_inventory(self):
        path = Path(__file__).resolve().parents[1] / "docs" / "google-device-catalog.json"
        types = json.loads(path.read_text(encoding="utf-8"))["types"]
        self.assertEqual(len(types), 82)
        self.assertEqual(types["SCENE"]["required"], ["Scene"])
        self.assertEqual(types["LIGHT"]["required"], ["OnOff"])
        self.assertIn("FanSpeed", types["FAN"]["required"])
        for name, traits in types.items():
            self.assertFalse(set(traits["required"]) & set(traits["recommended"]), name)
