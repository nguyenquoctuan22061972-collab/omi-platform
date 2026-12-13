"""Static security checks for the standalone Content Factory UI."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / "apps" / "content-factory" / "ui"


class TestContentFactoryUI(unittest.TestCase):
    def test_ui_uses_affos_api_and_no_browser_secret_storage(self):
        html = (UI / "index.html").read_text(encoding="utf-8")
        js = (UI / "app.js").read_text(encoding="utf-8")
        self.assertIn('<script src="./app.js" defer></script>', html)
        self.assertIn("/affos/content/v1/", js)
        self.assertIn("Authorization", js)
        self.assertNotIn("localStorage", js)
        self.assertNotIn("sessionStorage", js)
        self.assertNotIn("window.claude", js)

    def test_ui_has_no_direct_provider_or_live_publish_calls(self):
        js = (UI / "app.js").read_text(encoding="utf-8")
        for forbidden in ("generativelanguage.googleapis.com", "api.creatomate.com",
                          "youtube/v3/videos", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
            self.assertNotIn(forbidden, js)
        self.assertIn("no model was called", js)
        self.assertIn("Nothing was uploaded", js)


if __name__ == "__main__":
    unittest.main()
