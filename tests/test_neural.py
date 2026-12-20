from importlib.util import find_spec
from unittest import TestCase, skipUnless


class Stub:
    name = "test"

    def encode(self, texts, query=False):
        from mailsearch.neural import normalized
        return normalized([[1, 0] if "рейс" in t or query else [0, 1] for t in texts])


@skipUnless(find_spec("numpy"), "install [neural]")
class VectorTest(TestCase):
    def test_flat(self):
        from mailsearch.neural import VectorIndex
        rows = [{"raw": "отель"}, {"raw": "рейс"}]
        v = VectorIndex(Stub(), rows)
        self.assertEqual(v.search("самолет", minimum=0.1), [(rows[1], 1.0)])
        self.assertEqual(VectorIndex(Stub(), []).search("тест"), [])

    @skipUnless(find_spec("usearch"), "install [neural]")
    def test_ann(self):
        from mailsearch.neural import VectorIndex
        rows = [{"raw": "отель"}, {"raw": "рейс"}]
        v = VectorIndex(Stub(), rows, ann=True)
        self.assertEqual(v.search("самолет"), v.search("самолет", exhaustive=True))

    def test_end_to_end_and_rebuild(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from mailsearch import Index
        idx = Index(encoder=Stub())
        self.addCleanup(idx.close)
        with TemporaryDirectory() as folder:
            f = Path(folder) / "ticket.txt"
            f.write_text("рейс", encoding="utf-8")
            idx.rebuild(folder)
            self.assertEqual(idx.search("самолет", exact=True), [])
            self.assertEqual(idx.search("самолет")[0].source, "ticket.txt")
            f.unlink()
            idx.rebuild(folder)
            self.assertEqual(idx.search("самолет"), [])
