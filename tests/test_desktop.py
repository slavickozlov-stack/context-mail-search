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
        finally:
            window.close()
