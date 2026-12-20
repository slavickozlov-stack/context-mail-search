"""Loopback-only IMAPS integration with temporary data and a temporary certificate."""

import os
import shutil
import socketserver
import ssl
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase, skipUnless
from unittest.mock import patch

from mailsearch.workspace import Workspace

MESSAGE = b"Subject: Orion\r\nMessage-ID: <test@example.org>\r\n\r\nCryostat shipment\r\n"


class Inbox(socketserver.StreamRequestHandler):
    def setup(self):
        self.request = self.server.context.wrap_socket(self.request, server_side=True)
        self.request.settimeout(5)
        super().setup()

    def finish(self):
        try:
            super().finish()
        finally:
            self.request.close()

    def handle(self):
        self.wfile.write(b"* OK IMAP4rev1 local test\r\n")
        for line in self.rfile:
            tag, cmd = line.rstrip().split(b" ", 1)
            if cmd == b"CAPABILITY":
                data = b"* CAPABILITY IMAP4rev1\r\n"
            elif cmd.startswith(b"LOGIN "):
                data = b""
            elif cmd == b"EXAMINE INBOX":
                data = b"* 1 EXISTS\r\n* OK [UIDVALIDITY 45] stable\r\n"
            elif cmd == b"UID SEARCH ALL":
                data = b"* SEARCH 1\r\n"
            elif cmd == b"UID FETCH 1 (RFC822.SIZE)":
                data = b"* 1 FETCH (UID 1 RFC822.SIZE %d)\r\n" % len(MESSAGE)
            elif cmd == b"UID FETCH 1 (BODY.PEEK[])":
                self.server.downloads += 1
                data = b"* 1 FETCH (UID 1 BODY[] {%d}\r\n" % len(MESSAGE) + MESSAGE + b")\r\n"
            elif cmd == b"LOGOUT":
                self.wfile.write(b"* BYE done\r\n" + tag + b" OK logout\r\n")
                return
            else:
                self.wfile.write(tag + b" BAD unsupported\r\n")
                continue
            self.wfile.write(data + tag + b" OK done\r\n")


@skipUnless(
    shutil.which("openssl") and os.getenv("MAILSEARCH_TEST_IMAPS") == "1",
    "opt in to loopback IMAPS",
)
class LocalImportTest(TestCase):
    def test_import_twice_and_find(self):
        with TemporaryDirectory() as work:
            folder = Path(work)
            cert = folder / "test.crt"
            key = folder / "test.key"
            subprocess.run(
                [
                    "openssl",
                    "req",
                    "-x509",
                    "-newkey",
                    "rsa:2048",
                    "-nodes",
                    "-days",
                    "1",
                    "-subj",
                    "/CN=localhost",
                    "-addext",
                    "subjectAltName=IP:127.0.0.1",
                    "-keyout",
                    str(key),
                    "-out",
                    str(cert),
                ],
                check=True,
                capture_output=True,
            )
            server = socketserver.TCPServer(("127.0.0.1", 0), Inbox)
            server.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            server.context.load_cert_chain(cert, key)
            server.downloads = 0
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            ws = Workspace(folder / "state", folder / "models")
            try:
                with patch.dict(os.environ, {"SSL_CERT_FILE": str(cert)}):
                    for _ in range(2):
                        ws.mail(
                            "127.0.0.1",
                            "test@example.org",
                            "fictional",
                            5,
                            server.server_address[1],
                        )
                self.assertEqual(server.downloads, 1)
                self.assertEqual(ws.search("cryostat", False)[0].source, "Почта/1.eml")
                self.assertEqual((ws.sources["Почта"] / "1.eml").read_bytes(), MESSAGE)
            finally:
                ws.close()
                server.shutdown()
                server.server_close()
                thread.join(3)
