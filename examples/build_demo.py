"""Generate a demo when invoked as a script or imported by the tests."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mailsearch.demo import build

if __name__ == "__main__":
    folder = Path("demo-mail")
    if folder.exists():
        raise SystemExit("Папка demo-mail уже существует. Выберите пустой каталог.")
    build(folder)
    print("Создана папка demo-mail")
