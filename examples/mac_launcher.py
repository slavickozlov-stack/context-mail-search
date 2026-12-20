"""Build a relocatable macOS launcher next to this checkout's virtual environment."""

import os
import plistlib
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def create(root):
    if sys.platform != "darwin" or not (root / ".venv/bin/python").is_file():
        raise SystemExit("Нужны macOS и виртуальная среда проекта .venv")
    target = root / "Контекст.app"
    if target.exists():
        raise SystemExit("Контекст.app уже существует")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.path.insert(0, str(root))
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QApplication

    from mailsearch.gui import LENS

    app = QApplication.instance() or QApplication([])
    with TemporaryDirectory(dir=root) as work:
        bundle = Path(work) / target.name
        contents = bundle / "Contents"
        resources = contents / "Resources"
        resources.mkdir(parents=True)
        executable = contents / "MacOS" / "ContextSearch"
        executable.parent.mkdir()
        executable.write_text(
            """#!/bin/zsh
set -eu
cd "${0:A:h}/../../.."
exec .venv/bin/python -m mailsearch.gui
""",
            encoding="utf-8",
        )
        executable.chmod(0o755)
        metadata = {
            "CFBundleName": "Контекст",
            "CFBundleDisplayName": "Контекст",
            "CFBundleIdentifier": "org.contextmailsearch.desktop",
            "CFBundlePackageType": "APPL",
            "CFBundleExecutable": executable.name,
            "CFBundleVersion": "1",
            "CFBundleIconFile": "Search.icns",
            "NSHighResolutionCapable": True,
            "NSDocumentsFolderUsageDescription": "Для поиска в выбранной папке.",
            "NSDownloadsFolderUsageDescription": "Для поиска в выбранной папке.",
            "NSDesktopFolderUsageDescription": "Для поиска в выбранной папке.",
        }
        (contents / "Info.plist").write_bytes(plistlib.dumps(metadata))
        icons = Path(work) / "Search.iconset"
        icons.mkdir()
        for points in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                size = points * scale
                suffix = "@2x" if scale == 2 else ""
                svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 32 32">
                <rect x="2" y="2" width="28" height="28" rx="6" fill="#12243e"/>
                <path transform="translate(6 6) scale(.84)" d="{LENS}" stroke="#75d9cf" fill="none" stroke-width="1.85" stroke-linecap="round"/>
                </svg>"""
                pix = QPixmap()
                dest = icons / f"icon_{points}x{points}{suffix}.png"
                if not pix.loadFromData(svg.encode(), "SVG") or not pix.save(str(dest)):
                    raise RuntimeError("Ошибка создания значка")
        subprocess.run(
            ["iconutil", "-c", "icns", str(icons), "-o", str(resources / "Search.icns")], check=True
        )
        bundle.rename(target)
    print(target)
    app.quit()


if __name__ == "__main__":
    create(Path(__file__).resolve().parents[1])
