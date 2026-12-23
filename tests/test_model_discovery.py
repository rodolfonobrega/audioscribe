import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

_MOD_PATH = Path(__file__).resolve().parent.parent / "core" / "model_discovery.py"
_SPEC = importlib.util.spec_from_file_location("model_discovery", _MOD_PATH)
model_discovery = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(model_discovery)


class ModelDiscoveryTests(unittest.TestCase):
    def test_openrouter_and_typesafe_live_aliases(self):
        def fake_get_json(url, headers=None, timeout=10.0):
            if "output_modalities=decisions" in url:
                return {"data": [{"id": "~typesafe/jev-latest"}, {"id": "typesafe/jev-1.16"}]}
            return {"data": [{"id": "google/gemini-2.5-flash"}]}

        with patch.object(model_discovery, "_get_json", side_effect=fake_get_json):
            or_models = model_discovery.discover_models("https://openrouter.ai/api/v1", None, "openrouter")
            or_ids = [m["id"] for m in or_models]
            self.assertIn("~typesafe/jev-latest", or_ids)
            self.assertIn("google/gemini-2.5-flash", or_ids)

            ts_models = model_discovery.discover_models("https://api.typesafe.ai", None, "typesafe")
            self.assertEqual([m["id"] for m in ts_models], ["jev-1.16", "jev-latest"])

    def test_gemini_native_and_anthropic_headers(self):
        seen = []

        def fake_get_json(url, headers=None, timeout=10.0):
            seen.append((url, headers))
            if "generativelanguage.googleapis.com" in url:
                return {
                    "models": [
                        {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
                        {"name": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]},
                    ]
                }
            return {"data": [{"id": "claude-haiku-4-5", "display_name": "Claude Haiku 4.5"}]}

        with patch.object(model_discovery, "_get_json", side_effect=fake_get_json):
            gem = model_discovery.discover_models("https://generativelanguage.googleapis.com/v1beta", "g-key", "gemini")
            self.assertEqual([m["id"] for m in gem], ["gemini-2.5-flash"])
            self.assertEqual(seen[0][1]["x-goog-api-key"], "g-key")

            ant = model_discovery.discover_models("https://api.anthropic.com/v1", "a-key", "anthropic")
            self.assertEqual([m["id"] for m in ant], ["claude-haiku-4-5"])
            self.assertEqual(seen[1][1]["x-api-key"], "a-key")
            self.assertEqual(seen[1][1]["anthropic-version"], "2023-06-01")

    def test_discovery_error_redacts_secret(self):
        err = model_discovery.discovery_error(RuntimeError("bad key sk-secret-999"), secret="sk-secret-999")
        self.assertNotIn("sk-secret-999", err["message"])
        self.assertIn("[redacted]", err["message"])


if __name__ == "__main__":
    unittest.main()
