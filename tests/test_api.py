from importlib.util import find_spec
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch


@skipUnless(find_spec("fastapi") and find_spec("httpx"), "install [api,test]")
class ApiTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.token = secrets.token_hex(32)
        env = patch.dict(os.environ, {"MAILSEARCH_ROOT": tmp.name,
                                     "MAILSEARCH_TOKEN": self.token}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def test_require_secret(self):
        from mailsearch.api import create_app
        del os.environ["MAILSEARCH_TOKEN"]
        with self.assertRaises(RuntimeError):
            create_app()

    def test_search_auth_paging_and_deletion(self):
        from fastapi.testclient import TestClient
        from mailsearch.api import create_app
        for n in range(3):
            (self.root / str(n)).with_suffix(".txt").write_text("invoice", encoding="utf-8")
        with TestClient(create_app()) as api:
            path = "/v1/search"
            body = {"query": "invoice", "limit": 1}
            self.assertEqual(api.post(path, json=body).status_code, 401)
            self.assertEqual(api.post("/v1/reindex").status_code, 401)
            api.headers.update({"Authorization": "Bearer " + self.token})
            self.assertEqual(api.post(path, json={**body, "folder": "/"}).status_code, 422)
            page = api.post(path, json=body)
            self.assertEqual(page.headers["cache-control"], "no-store")
            data = page.json()
            self.assertEqual(data["total"], 3)
            cursor = dict(body, snapshot=data["snapshot"], offset=data["next_offset"])
            self.assertNotEqual(data["hits"], api.post(path, json=cursor).json()["hits"])
            (self.root / "1.txt").unlink()
            self.assertEqual(api.post("/v1/reindex").status_code, 200)
            self.assertEqual(api.post(path, json=cursor).status_code, 409)
            self.assertEqual(api.post(path, json=body).json()["total"], 2)
