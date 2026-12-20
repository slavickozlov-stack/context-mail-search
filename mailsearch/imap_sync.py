"""Opt-in, read-only IMAP export. Never invoked by the search API."""

import argparse
import getpass
import imaplib
import os
import re
import ssl
import tempfile
from pathlib import Path

from .readers import MAX_BYTES


def export(client, destination, *, limit=500, progress=None):
    """Use a separate local folder per account, mailbox and UIDVALIDITY."""
    if limit <= 0:
        raise ValueError("Лимит должен быть положительным")
    if client.select("INBOX", readonly=True)[0] != "OK":
        raise RuntimeError("Не удалось открыть INBOX")
    _, validity = client.response("UIDVALIDITY")
    if not validity or not validity[0] or not validity[0].isdigit():
        raise RuntimeError("Не получен UIDVALIDITY")
    root = Path(destination) / ("inbox-" + validity[0].decode("ascii"))
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink():
        raise ValueError("Каталог не должен быть ссылкой")
    status, messages = client.uid("SEARCH", None, "ALL")
    if status != "OK":
        raise RuntimeError("Ошибка перечисления писем")
    downloaded = skipped = 0
    for uid in reversed(messages[0].split()):
        if not uid.isdigit():
            raise ValueError("Недопустимый UID")
        path = root / (uid.decode("ascii") + ".eml")
        if path.exists() or path.is_symlink():
            continue
        if downloaded >= limit:
            break
        if progress:
            progress(f"Получено писем · {downloaded} из {limit} максимум")
        status, sizes = client.uid("FETCH", uid, "(RFC822.SIZE)")
        size = re.search(rb"RFC822\.SIZE (\d+)", sizes[0] or b"") if status == "OK" else None
        if not size or int(size[1]) > MAX_BYTES:
            skipped += 1
            continue
        status, parts = client.uid("FETCH", uid, "(BODY.PEEK[])")
        raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
        if status != "OK" or not raw or len(raw) != int(size[1]):
            skipped += 1
            continue
        with tempfile.NamedTemporaryFile(dir=root, prefix=".mail-") as tmp:
            tmp.write(raw)
            tmp.flush()
            # Atomic publication without replacing a user's existing file.
            os.link(tmp.name, path)
        downloaded += 1
    return root, downloaded, skipped


def sync(destination, host, user, password, port=993, limit=500, progress=None):
    target = destination.expanduser().resolve()
    account = f"{host}:{port}/{user}"
    import hashlib

    folder = target / hashlib.sha256(account.encode()).hexdigest()[:24]
    with imaplib.IMAP4_SSL(
        host, port, ssl_context=ssl.create_default_context(), timeout=40
    ) as client:
        client.login(user, password)
        return export(client, folder, limit=limit, progress=progress)


def main():
    parser = argparse.ArgumentParser(description="Скачать копии из INBOX по IMAPS")
    parser.add_argument("destination", type=Path)
    parser.add_argument("--host", required=True)
    parser.add_argument("--user", required=True)
    parser.add_argument("--port", type=int, default=993)
    parser.add_argument("--limit", type=int, default=500)
    args = parser.parse_args()
    password = os.getenv("MAILSEARCH_IMAP_PASSWORD") or getpass.getpass("Пароль приложения: ")
    root, new, skipped = sync(
        args.destination, args.host, args.user, password, args.port, args.limit
    )
    print(f"{root} · новых {new} · пропусков {skipped}")


if __name__ == "__main__":
    main()
