from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from mailsearch import Index
from mailsearch.imap_sync import export


class IMAPTest(TestCase):
    def test_read_only_partial_and_idempotent(self):
        client = Mock()
        client.select.return_value = ("OK", [b"2"])
        client.response.return_value = ("UIDVALIDITY", [b"871"])
        data = b"Subject: Invoice\r\n\r\nProject"

        def uid(command, identifier, what):
            if command == "SEARCH":
                return "OK", [b"1 2"]
            self.assertEqual(command, "FETCH")
            if what == "(RFC822.SIZE)":
                size = len(data) if identifier == b"2" else 99_000_000
                return "OK", [f"1 (RFC822.SIZE {size})".encode()]
            self.assertEqual(what, "(BODY.PEEK[])")
            return "OK", [(b"1", data)]

        client.uid.side_effect = uid
        with TemporaryDirectory() as folder:
            root, new, skipped = export(client, folder)
            self.assertEqual((new, skipped), (1, 1))
            self.assertEqual((root / "2.eml").read_bytes(), data)
            self.assertEqual(export(client, folder)[1], 0)
            self.assertEqual(len(list(Path(folder).rglob("*.eml"))), 1)
            idx = Index()
            self.addCleanup(idx.close)
            idx.rebuild(root)
            self.assertEqual(idx.search("project")[0].source, "2.eml")
        client.select.assert_called_with("INBOX", readonly=True)

    def test_invalid_validity(self):
        client = Mock()
        client.select.return_value = ("OK", [b"1"])
        client.response.return_value = ("UIDVALIDITY", [b"../"])
        with self.assertRaises(RuntimeError):
            export(client, ".")
        client.uid.assert_not_called()

    def test_reply_links_and_removed_messages(self):
        with TemporaryDirectory() as folder:
            first = Path(folder) / "first.eml"
            first.write_bytes(b"Message-ID: <1@demo>\n\nInvoice")
            Path(folder, "next.eml").write_bytes(b"In-Reply-To: <1@demo>\n\nApproved")
            idx = Index()
            self.addCleanup(idx.close)
            idx.rebuild(folder)
            self.assertEqual([x.group for x in idx.search("invoice")], ["direct", "related"])
            self.assertEqual(idx.search("approved")[-1].source, "first.eml")
            first.unlink()
            idx.rebuild(folder)
            self.assertEqual(len(idx.search("approved")), 1)

    def test_headers_and_quotes_remain_searchable_but_do_not_expand(self):
        with TemporaryDirectory() as folder:
            for i in range(2):
                Path(folder, f"{i}.eml").write_text(
                    f"From: Anna <anna@example.org>\nSubject: Re: update\n\n"
                    f"ok {i}\n> Orion helium cryostat {i}\n-- \nRegional office",
                    encoding="utf-8",
                )
            Path(folder, "supply.txt").write_text("helium cryostat", encoding="utf-8")
            idx = Index()
            self.addCleanup(idx.close)
            self.assertFalse(idx.rebuild(folder))
            self.assertEqual(len(idx.search("anna@example.org")), 2)
            self.assertEqual(len(idx.search("Orion")), 2)
            self.assertEqual(len(idx.search("regional", exact=True)), 2)
