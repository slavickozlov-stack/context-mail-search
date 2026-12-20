import os
import secrets
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch
from zipfile import ZipFile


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

    def test_ui_protects_real_archive_and_preview_snapshot(self):
        from fastapi.testclient import TestClient

        from mailsearch.api import create_app

        path = self.root / "private.txt"
        path.write_text("Secret note", encoding="utf-8")
        with TestClient(create_app()) as api:
            page = api.get("/")
            self.assertEqual(page.status_code, 200)
            self.assertNotIn(self.token, page.text)
            self.assertNotIn("Secret note", page.text)
            self.assertFalse(api.get("/ui-mode").json()["demo"])
            for name in (
                "app.js", "icons.js", "stream.js", "style.css", "mark.svg",
                "manrope-cyrillic-wght-normal.woff2", "manrope-latin-wght-normal.woff2",
            ):
                self.assertEqual(api.get("/assets/" + name).status_code, 200)
            self.assertEqual(api.get("/v1/info").status_code, 401)
            url = "/v1/preview"
            body = {"source": path.name, "snapshot": "unknown"}
            self.assertEqual(api.post(url, json=body).status_code, 401)
            api.headers.update({"Authorization": "Bearer " + self.token})
            body["snapshot"] = api.get("/v1/info").json()["snapshot"]
            path.unlink()
            result = api.post(url, json=body)
            self.assertEqual(result.headers["cache-control"], "no-store")
            self.assertEqual(result.json()["text"], "Secret note")
            outside = dict(body, source="../not-indexed.txt")
            self.assertEqual(api.post(url, json=outside).status_code, 404)
            api.post("/v1/reindex")
            self.assertEqual(api.post(url, json=body).status_code, 409)

    def test_demo_filters_counts_and_links(self):
        from fastapi.testclient import TestClient

        from examples.web_demo import create_demo_app

        (self.root / "private.txt").write_text("Орион", encoding="utf-8")
        app = create_demo_app()
        self.addCleanup(app.state.demo_directory.cleanup)
        with TestClient(app) as api:
            self.assertTrue(api.get("/ui-mode").json()["demo"])
            url = "/v1/search"
            query = dict(query="Орион", details=True, since=None, until=None, order="newest")
            page = api.post(url, json=query).json()
            self.assertNotIn("private.txt", [h["source"] for h in page["hits"]])
            dates = [h["date"] for h in page["hits"]]
            self.assertEqual(dates, sorted(dates, reverse=True))
            counts = page["counts"]
            self.assertEqual(sum(counts.values()), 2 * page["total"])
            scoped = api.post(url, json=dict(query, kind="attachment", limit=1)).json()
            self.assertEqual(scoped["counts"], counts)
            self.assertEqual(scoped["next_offset"], 1)
            params = dict(query, sender="волков", since="2026-12-16", until="2026-12-16",
                          kind="attachment")
            match = api.post(url, json=params).json()
            self.assertEqual(match["total"], 1)
            hit = match["hits"][0]
            self.assertEqual(hit["kind"], "attachment")
            body = dict(source=hit["parent"], snapshot=match["snapshot"])
            letter = api.post("/v1/preview", json=body).json()
            self.assertIn(hit["source"], letter["attachments"])
            self.assertIn("смету", letter["text"])

    def test_zip_parent_and_bounded_text(self):
        from fastapi.testclient import TestClient

        from mailsearch.api import create_app
        from mailsearch.catalog import MAX_PREVIEW

        with ZipFile(self.root / "records.zip", "w") as archive:
            archive.writestr("data.txt", "invoice " * 5000)
        with TestClient(create_app()) as api:
            api.headers.update({"Authorization": "Bearer " + self.token})
            page = api.post("/v1/search", json={"query": "invoice", "details": True}).json()
            self.assertEqual(page["total"], 2)
            for hit in page["hits"]:
                body = dict(source=hit["source"], snapshot=page["snapshot"])
                result = api.post("/v1/preview", json=body).json()
                if hit["kind"] == "attachment":
                    self.assertTrue(result["truncated"])
                    self.assertEqual(len(result["text"]), MAX_PREVIEW)
                else:
                    self.assertEqual(len(result["attachments"]), 1)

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
            self.assertFalse(api.get("/v1/info").json()["can_reindex"])
            preview = dict(source="shared.txt", snapshot=a["snapshot"])
            result = api.post("/v1/preview", json=preview)
            self.assertEqual(result.json()["text"], "invoice first")
            self.assertEqual(api.post("/v1/reindex").status_code, 403)
            self.assertEqual(request("A_READ", "second").json()["hits"], [])
            b = request("B_READ").json()
            self.assertIn("second", b["hits"][0]["snippet"])
            self.assertEqual(api.post("/v1/preview", json=preview).status_code, 409)
            preview["snapshot"] = b["snapshot"]
            result = api.post("/v1/preview", json=preview)
            self.assertEqual(result.json()["text"], "invoice second")
            self.assertEqual(request("B_READ", snapshot=a["snapshot"]).status_code, 409)
            self.assertEqual(request("A_EDIT").json()["snapshot"], a["snapshot"])
            self.assertTrue(api.get("/v1/info").json()["can_reindex"])
            self.assertEqual(api.post("/v1/reindex").status_code, 200)
            self.assertEqual(request("B_READ", snapshot=b["snapshot"]).status_code, 200)
            self.assertEqual(request("A_READ", snapshot=a["snapshot"]).status_code, 409)

    def test_reject_unsafe_rules(self):
        import json

        from mailsearch.api import create_app

        path, rules = self.configure()
        link, target = self.root / "link", self.root / "first"
        try:
            link.symlink_to(target, target_is_directory=True)
        except OSError as exc:
            if getattr(exc, "winerror", None) != 1314:
                raise
            # Windows can create directory junctions without the symlink privilege.
            import _winapi

            _winapi.CreateJunction(str(target), str(link))
        self.assertTrue(link.samefile(target))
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
