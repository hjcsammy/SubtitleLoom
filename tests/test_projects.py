import json
import os
import tempfile
import unittest
from unittest import mock

from app import paths, server


class ProjectHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.video = os.path.join(self.tmp.name, "sample.mp4")
        with open(self.video, "wb") as f:
            f.write(b"")
        self.patcher = mock.patch.object(paths, "PROJECTS_DIR", os.path.join(self.tmp.name, "projects"))
        self.patcher.start()
        self.client = server.app.test_client()

    def tearDown(self):
        self.patcher.stop()
        self.tmp.cleanup()

    def test_backup_throttle_and_restore(self):
        main = server._project_path(self.video)
        with open(main, "w", encoding="utf-8") as f:
            json.dump({"cues": [{"text": "one"}], "partial": True}, f)
        backup = server._backup_project(self.video)
        self.assertTrue(backup and os.path.isfile(backup))
        self.assertEqual(server._backup_project(self.video), "")

        with open(main, "w", encoding="utf-8") as f:
            json.dump({"cues": [{"text": "two"}], "partial": False}, f)
        resp = self.client.post("/api/project/restore", json={
            "path": self.video, "name": os.path.basename(backup),
        })
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["project"]["cues"][0]["text"], "one")
        with open(main, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["cues"][0]["text"], "one")

    def test_save_copy_uses_dest(self):
        dest = os.path.join(self.tmp.name, "copy")
        resp = self.client.post("/api/project/save", json={
            "path": self.video,
            "dest": dest,
            "project": {"cues": [{"text": "copy"}], "partial": False},
        })
        self.assertEqual(resp.status_code, 200)
        saved = resp.get_json()["path"]
        self.assertTrue(saved.endswith(".ssub.json"))
        self.assertTrue(os.path.isfile(saved))
        with open(saved, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["cues"][0]["text"], "copy")
        self.assertFalse(os.path.isfile(server._project_path(self.video)))


if __name__ == "__main__":
    unittest.main()
