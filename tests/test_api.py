import os
import secrets
from importlib.util import find_spec
from pathlib import Path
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
        env = patch.dict(
            os.environ, {"MAILSEARCH_ROOT": tmp.name, "MAILSEARCH_TOKEN": self.token}, clear=True
        )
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

    def configure(self):
        import json

        for group in ("first", "second"):
            folder = self.root / group
            folder.mkdir()
            (folder / "shared.txt").write_text("invoice " + group, encoding="utf-8")
        rules = []
        for key, folder, role in [
            ("A_READ", "first", "reader"),
            ("A_EDIT", "first", "editor"),
            ("B_READ", "second", "reader"),
        ]:
            rules.append({"token_env": key, "folder": folder, "role": role})
            os.environ[key] = secrets.token_urlsafe(36)
        path = self.root / "access.json"
        path.write_text(json.dumps(rules), encoding="utf-8")
        os.environ["MAILSEARCH_ACCESS_FILE"] = str(path)
        return path, rules

    def test_isolated_accounts_and_roles(self):
        from fastapi.testclient import TestClient

        from mailsearch.api import create_app

        self.configure()
        with TestClient(create_app()) as api:
            path = "/v1/search"

            def request(key, query="invoice", **extra):
                api.headers["Authorization"] = "Bearer " + os.environ[key]
                return api.post(path, json={"query": query, **extra})

            self.assertEqual(request("MAILSEARCH_TOKEN").status_code, 401)
            a = request("A_READ").json()
            self.assertEqual(a["total"], 1)
            self.assertIn("first", a["hits"][0]["snippet"])
            self.assertEqual(api.post("/v1/reindex").status_code, 403)
            self.assertEqual(request("A_READ", "second").json()["hits"], [])
            b = request("B_READ").json()
            self.assertIn("second", b["hits"][0]["snippet"])
            self.assertEqual(request("B_READ", snapshot=a["snapshot"]).status_code, 409)
            self.assertEqual(request("A_EDIT").json()["snapshot"], a["snapshot"])
            self.assertEqual(api.post("/v1/reindex").status_code, 200)
            self.assertEqual(request("B_READ", snapshot=b["snapshot"]).status_code, 200)
            self.assertEqual(request("A_READ", snapshot=a["snapshot"]).status_code, 409)

    def test_reject_unsafe_rules(self):
        import json

        from mailsearch.api import create_app

        path, rules = self.configure()
        (self.root / "link").symlink_to(self.root / "first", target_is_directory=True)
        for folder in ("", "..", "link", "../first", str(self.root)):
            rules[0]["folder"] = folder
            path.write_text(json.dumps(rules))
            with self.assertRaises(RuntimeError):
                create_app()
        rules[0]["folder"] = "first"
        path.write_text(json.dumps(rules))
        os.environ["A_EDIT"] = os.environ["A_READ"]
        with self.assertRaises(RuntimeError):
            create_app()
