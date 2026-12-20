import os
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest import TestCase, skipUnless
from unittest.mock import patch

from mailsearch.workspace import Workspace


class DesktopTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ws = Workspace(self.root / "state", self.root / "models")
        self.addCleanup(self.ws.close)

    def test_mail_and_documents_share_context(self):
        docs = self.root / "docs"
        docs.mkdir()
        (docs / "order.txt").write_text("Орион криостат гелий сегодня", encoding="utf-8")
        (docs / "other.txt").write_text("Криостат гелий", encoding="utf-8")
        self.ws.folder(docs)
        self.assertEqual(len(self.ws.search("Орион", False)), 1)
        box = self.root / "inbox"
        box.mkdir()
        (box / "1.eml").write_text(
            "Subject: work\nContent-Type: text/plain; charset=utf-8\n\nОрион гелий криостат заказ",
            encoding="utf-8",
        )
        with patch("mailsearch.workspace.sync", return_value=(box, 1, 0)):
            self.ws.mail("imap.example.org", "demo", "fake", 5)
        self.assertEqual(
            {h.source for h in self.ws.search("Орион", False)},
            {"Папка/order.txt", "Почта/1.eml", "Папка/other.txt"},
        )
        self.assertEqual(len(self.ws.search("Орион", True)), 2)
        self.ws.update({})
        self.assertEqual(self.ws.count, 0)

    @skipUnless(find_spec("PySide6"), "install [gui]")
    def test_offscreen_search_and_filter(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from mailsearch.gui import MailDialog, QApplication, Window

        app = QApplication.instance() or QApplication([])
        window = Window(self.ws)
        window.show()

        def wait():
            end = monotonic() + 10
            while window.job and monotonic() < end:
                app.processEvents()
            self.assertIsNone(window.job)

        try:
            window.demo.click()
            wait()
            self.assertEqual(len(window.visible), 3)
            window.tabs.button(1).click()
            self.assertEqual(len(window.visible), 1)
            window.tabs.button(0).click()
            window.direct.click()
            wait()
            self.assertEqual(len(window.visible), 2)
            form = MailDialog(window)
            self.assertFalse(form.submit.isEnabled())
            form.address.setText("test@example.org")
            form.host.setText("imap.example.org")
            form.secret.setText("test-only")
            self.assertTrue(form.submit.isEnabled())
            self.assertNotEqual(form.secret.displayText(), form.secret.text())
            with (
                patch.object(MailDialog, "exec", return_value=1),
                patch.object(self.ws, "mail", return_value="test"),
            ):
                window.mail()
                wait()
            self.assertTrue(window.query.isEnabled())

            def long_job():
                while True:
                    self.ws.progress("test")

            window.start(long_job)
            window.cancel.click()
            wait()
            self.assertIn("отменена", window.status.text())
            self.assertTrue(window.go.isEnabled())
        finally:
            window.close()

    def test_persistent_snapshot_and_removal(self):
        docs = self.root / "docs"
        order = docs / "orders" / "order.txt"
        order.parent.mkdir(parents=True)
        order.write_text("Орион", encoding="utf-8")
        self.ws.folder(docs)
        self.assertTrue(self.ws.snapshot.is_file())
        # Windows access control lists are not represented by POSIX mode bits.
        if os.name == "posix":
            self.assertEqual(self.ws.snapshot.stat().st_mode & 0o077, 0)
        new = Workspace(self.ws.home, self.ws.models)
        self.addCleanup(new.close)
        with patch("mailsearch.Index.rebuild_sources", side_effect=AssertionError):
            new.resume()
        self.assertEqual([h.source for h in new.search("Орион", True)], ["Папка/orders/order.txt"])
        order.unlink()
        new.resume()
        self.assertFalse(new.search("Орион", True))
        new.update({})
        self.assertFalse(new.snapshot.exists())

    @skipUnless(find_spec("numpy"), "install [neural]")
    def test_vector_snapshot_and_thread(self):
        from mailsearch import Index
        from mailsearch.snapshot import fingerprint, restore, save
        from tests.test_neural import Stub

        docs = self.root / "docs"
        docs.mkdir()
        (docs / "one.eml").write_text("Message-ID: <A>\n\nflight", encoding="utf-8")
        (docs / "two.eml").write_text("In-Reply-To: <A>\n\nanswer", encoding="utf-8")
        sources = {"": docs}
        index = Index(encoder=Stub())
        self.addCleanup(index.close)
        index.rebuild_sources(sources)
        save(self.ws.snapshot, index, sources, [], fingerprint(sources, self.ws.models))
        other = Index(encoder=Stub())
        self.addCleanup(other.close)
        with patch.object(other.encoder, "encode", side_effect=AssertionError):
            restore(self.ws.snapshot, other, self.ws.models)
        self.assertEqual(index.links, other.links)
        self.assertEqual(index.search("flight"), other.search("flight"))

    def test_cancel_update_keeps_previous_results(self):
        from concurrent.futures import CancelledError

        docs = self.root / "docs"
        docs.mkdir()
        (docs / "order.txt").write_text("Орион", encoding="utf-8")
        self.ws.folder(docs)
        (docs / "new.txt").write_text("Вега", encoding="utf-8")

        def cancel(message):
            if "Завершаем" in message:
                raise CancelledError

        self.ws.progress = cancel
        with self.assertRaises(CancelledError):
            self.ws.folder(docs)
        self.assertFalse(self.ws.search("Вега", True))
        self.assertEqual(len(self.ws.search("Орион", True)), 1)
