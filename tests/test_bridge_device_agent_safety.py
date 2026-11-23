import importlib.util
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
AGENT_PATH = ROOT / "kit-source-v11.23" / "bridge_device_agent.py"
SPEC = importlib.util.spec_from_file_location("bridge_device_agent_safety", AGENT_PATH)
AGENT = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(AGENT)


class BridgeDeviceAgentSafetyTests(unittest.TestCase):
    def test_legacy_bridge_secret_names_are_excluded(self):
        for name in (
            "old-bridge.key.txt",
            "old-tokens-full.json.txt",
            "old-tokens-main.json.txt",
            "old-credentials.json.txt",
            "bridge-private-key.pem",
            "public-key.pem",
        ):
            with self.subTest(name=name):
                self.assertTrue(AGENT._is_secret(name))

    def test_legacy_bridge_folder_is_never_traversed(self):
        self.assertIsNotNone(AGENT._blocked(("BRIDGE-LAPTOP",)))

    def test_manifest_excludes_bridge_key_and_token_material(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy = root / "BRIDGE-LAPTOP"
            legacy.mkdir()
            (legacy / "bridge.js").write_text("legacy code", encoding="utf-8")
            (legacy / "bridge-private-key.pem").write_text("private", encoding="utf-8")
            (root / "old-bridge.key.txt").write_text("key bytes", encoding="utf-8")
            (root / "old-tokens-full.json.txt").write_text("token bytes", encoding="utf-8")
            (root / "ordinary-note.txt").write_text("ordinary metadata candidate", encoding="utf-8")

            manifest = AGENT.build_manifest([root], do_hash=False)

            self.assertEqual(manifest["completion"], "complete")
            self.assertFalse(manifest["reads_file_contents"])
            self.assertEqual(manifest["file_count"], 1)
            self.assertEqual(Path(manifest["files"][0]["path"]).name, "ordinary-note.txt")
            self.assertNotIn("private", str(manifest).lower())
            self.assertNotIn("token bytes", str(manifest).lower())


if __name__ == "__main__":
    unittest.main()
