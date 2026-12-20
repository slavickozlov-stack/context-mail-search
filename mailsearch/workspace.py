"""Private, local sources for one desktop user."""

from pathlib import Path
from tempfile import TemporaryDirectory

from . import Index, snapshot
from .demo import build
from .imap_sync import sync


class Workspace:
    def __init__(self, home=None, models=None):
        self.home = Path(home or Path.home() / ".context-mail-search")
        self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.snapshot = self.home.resolve() / "index.sqlite"
        self.models = Path(models or ".models")
        self.sources = {}
        self.index = None
        self.demo = None
        self.warnings = []
        self.count = 0
        self.progress = None

    def close(self):
        if self.index:
            self.index.close()
        if self.demo:
            self.demo.cleanup()

    def prepare(self):
        if self.index is None:
            encoder = None
            if (self.models / "bge/model.onnx").is_file():
                from .neural import Encoder

                encoder = Encoder(self.models, "bge")
            self.index = Index(encoder=encoder, shared=True)

    def resume(self):
        self.prepare()
        try:
            sources, warnings = snapshot.restore(self.snapshot, self.index, self.models)
        except Exception:
            self.index.close()
            self.index = None
            raise
        if warnings is None:
            return self.update(sources)
        return self.ready(sources, warnings)

    def update(self, sources):
        self.prepare()
        persist = bool(sources) and "Пример" not in sources
        stamp = snapshot.fingerprint(sources, self.models) if persist else None
        if not persist:
            self.snapshot.unlink(missing_ok=True)
        warnings = self.index.rebuild_sources(sources, progress=self.progress if sources else None)
        if persist:
            try:
                snapshot.save(self.snapshot, self.index, sources, warnings, stamp)
            except (OSError, snapshot.sqlite3.Error):
                warnings.append("Не удалось сохранить индекс на диск")
        return self.ready(sources, warnings)

    def ready(self, sources, warnings):
        self.sources = sources
        self.warnings = warnings
        self.count = self.index.db.execute("SELECT COUNT(DISTINCT source) FROM chunks").fetchone()[
            0
        ]
        return f"В индексе · {self.count}"

    def example(self):
        if not self.demo:
            self.demo = TemporaryDirectory()
            build(Path(self.demo.name))
        return self.update({"Пример": Path(self.demo.name)})

    def replace(self, name, path):
        sources = {k: v for k, v in self.sources.items() if k != "Пример"}
        sources[name] = Path(path).resolve(strict=True)
        return self.update(sources)

    def folder(self, path):
        root = Path(path).resolve(strict=True)
        if root == self.home or self.home in root.parents:
            raise ValueError("Выберите отдельную папку с документами")
        return self.replace("Папка", root)

    def mail(self, host, user, password, limit, port=993):
        path, added, skipped = sync(
            self.home / "mail", host, user, password, port=port, limit=limit, progress=self.progress
        )
        return self.replace("Почта", path) + f"  ·  Новых писем {added}  ·  Пропущено {skipped}"

    def search(self, query, direct):
        if not self.index or not self.sources:
            raise ValueError("Добавьте источник")
        return self.index.search(query, exact=direct, exhaustive=True)
