import json
import tempfile
import unittest
from pathlib import Path

from examples.build_demo import build
from mailsearch import Index


class SearchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.index = Index()
        self.addCleanup(self.index.close)

    def test_judgments(self):
        build(self.root)
        self.assertEqual(self.index.rebuild(self.root), [])
        path = Path(__file__).parents[1] / "examples/judgments.json"
        for query, groups in json.loads(path.read_text(encoding="utf-8")).items():
            with self.subTest(query=query):
                hits = self.index.search(query)
                expected = {
                    name: group
                    for group, names in groups.items()
                    if group != "irrelevant"
                    for name in names
                }
                self.assertEqual({h.source: h.group for h in hits}, expected)
                self.assertEqual(len(hits), len(expected))
                self.assertTrue(all(h.snippet and h.reason for h in hits))

    def test_no_candidate_cap_or_stale_documents(self):
        for i in range(125):
            (self.root / f"{i}.txt").write_text("Договор №42", encoding="utf-8")
        self.index.rebuild(self.root)
        self.assertEqual(len(self.index.search("договор")), 125)
        (self.root / "1.txt").unlink()
        self.index.rebuild(self.root)
        self.assertEqual(len(self.index.search("договор")), 124)

    def test_no_expansion_from_duplicate_messages(self):
        for i in range(5):
            (self.root / f"{i}.txt").write_text("Орион криостат гелий", encoding="utf-8")
        (self.root / "other.txt").write_text("Криостат гелий", encoding="utf-8")
        self.index.rebuild(self.root)
        self.assertEqual(len(self.index.search("Орион")), 5)

    def test_html_script_and_hidden_folder(self):
        (self.root / ".private").mkdir()
        (self.root / ".private/hidden.txt").write_text("Орион", encoding="utf-8")
        (self.root / "page.html").write_text(
            "<script>Орион</script><p>Счёт к оплате</p>", encoding="utf-8"
        )
        self.index.rebuild(self.root)
        self.assertFalse(self.index.search("Орион"))
        self.assertEqual(self.index.search("счет")[0].source, "page.html")

    def test_docx_split_runs_and_corrupt_file(self):
        from zipfile import ZipFile

        with ZipFile(self.root / "акт.docx", "w") as archive:
            archive.writestr(
                "word/document.xml",
                '<w:document xmlns:w="urn:test"><w:p><w:r><w:t>Дого</w:t>'
                "</w:r><w:r><w:t>вор</w:t></w:r></w:p></w:document>",
            )
        (self.root / "broken.docx").write_bytes(b"not a zip")
        warnings = self.index.rebuild(self.root)
        self.assertEqual(len(warnings), 1)
        self.assertIn("broken.docx", warnings[0])
        self.assertEqual(self.index.search("договора")[0].source, "акт.docx")

    def test_html_mail_and_same_name_attachments(self):
        from email.message import EmailMessage

        msg = EmailMessage()
        msg["Subject"] = "Заказ"
        msg.set_content("<p>Отпуск</p>", subtype="html")
        for text in ["Оплата за май", "Оплата за июнь"]:
            msg.add_attachment(text, filename="счёт.txt")
        (self.root / "a.eml").write_bytes(msg.as_bytes())
        self.index.rebuild(self.root)
        self.assertEqual(len(self.index.search("отпуск")), 1)
        self.assertEqual(len(self.index.search("оплата", exact=True)), 2)
        self.assertEqual(len(self.index.search("оплата")), 3)

    def test_no_query_operators_or_identifier_collision(self):
        (self.root / "one.txt").write_text("U-235", encoding="utf-8")
        (self.root / "two.txt").write_text("U-238", encoding="utf-8")
        self.index.rebuild(self.root)
        self.assertEqual(len(self.index.search("U-235")), 1)
        self.assertFalse(self.index.search('U-235" OR "U-238'))
        with self.assertRaises(ValueError):
            self.index.search("...")

    def test_late_passage_and_direct_only(self):
        (self.root / "long.txt").write_text("слово " * 400 + "Служебная поездка", encoding="utf-8")
        self.index.rebuild(self.root)
        self.assertFalse(self.index.search("командировка", exact=True))
        self.assertIn("Служебная поездка", self.index.search("командировка")[0].snippet)

    def test_index_write_failure_keeps_previous_snapshot(self):
        import sqlite3

        path = self.root / "project.txt"
        path.write_text("Орион", encoding="utf-8")
        self.index.rebuild(self.root)
        path.write_text("Вега", encoding="utf-8")

        def deny_insert(action, table, column, db, trigger):
            if action == sqlite3.SQLITE_INSERT and table == "chunks":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        self.index.db.set_authorizer(deny_insert)
        with self.assertRaises(sqlite3.DatabaseError):
            self.index.rebuild(self.root)
        self.index.db.set_authorizer(None)
        self.assertEqual(len(self.index.search("Орион")), 1)
        self.assertFalse(self.index.search("Вега"))

    def test_common_template_is_not_context(self):
        for i in range(100):
            title = "Орион криостат гелий" if i < 2 else "Отгрузка"
            (self.root / f"{i}.txt").write_text(
                f"{title} Подтверждена заявка номер {i}", encoding="utf-8"
            )
        (self.root / "match.txt").write_text("Криостат гелий", encoding="utf-8")
        self.index.rebuild(self.root)
        results = self.index.search("Орион")
        self.assertEqual(len(results), 3)
        self.assertEqual(results[-1].source, "match.txt")
