import unittest

from app import i18n, models_registry, server
from app.main import _dialog_file_types


class BackendLanguageTests(unittest.TestCase):
    def setUp(self):
        self._previous = i18n.current()
        self.client = server.app.test_client()

    def tearDown(self):
        i18n.set_current(self._previous)

    def test_tr_switches_language_and_formats(self):
        i18n.set_current("zh-Hans")
        self.assertEqual(i18n.tr("已识别 {n} 句", "Recognized {n} cues", n=2), "已识别 2 句")
        i18n.set_current("en")
        self.assertEqual(i18n.tr("已识别 {n} 句", "Recognized {n} cues", n=2), "Recognized 2 cues")

    def test_api_errors_follow_request_language(self):
        missing = "not-a-real-file.mp4"
        zh = self.client.post("/api/import", json={"path": missing},
                              headers={"X-UI-Lang": "zh-Hans"}).get_json()
        self.assertEqual(zh["error"], f"文件不存在: {missing}")
        en = self.client.post("/api/import", json={"path": missing},
                              headers={"X-UI-Lang": "en"}).get_json()
        self.assertEqual(en["error"], f"File not found: {missing}")

    def test_text_pack_sets_backend_language(self):
        self.client.get("/api/text?lang=en")
        self.assertEqual(i18n.current(), "en")

    def test_model_catalog_has_english_labels(self):
        self.assertTrue(all(m.get("label_en") for m in models_registry.catalog()))

    def test_desktop_dialog_filters_follow_language(self):
        self.assertIn("Media files", _dialog_file_types("en", "media")[0])
        self.assertIn("Subtitle files", _dialog_file_types("en", "subtitle")[0])
        self.assertIn("媒体文件", _dialog_file_types("zh-Hans", "media")[0])


if __name__ == "__main__":
    unittest.main()
