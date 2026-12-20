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

    def test_reuse_and_prune_vectors_on_refresh(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import Mock

        from mailsearch import Index

        encoder = Stub()
        encoder.encode = Mock(wraps=encoder.encode)
        idx = Index(encoder=encoder)
        self.addCleanup(idx.close)
        with TemporaryDirectory() as folder:
            a = Path(folder) / "a.txt"
            b = Path(folder) / "b.txt"
            a.write_text("рейс", encoding="utf-8")
            b.write_text("отель", encoding="utf-8")
            idx.rebuild(folder)
            idx.rebuild(folder)
            self.assertEqual(encoder.encode.call_count, 1)
            a.write_text("новый рейс", encoding="utf-8")
            idx.rebuild(folder)
            self.assertEqual(len(encoder.encode.call_args.args[0]), 1)
            b.unlink()
            idx.rebuild(folder)
            self.assertEqual(len(idx.vectors.rows), 1)
            self.assertEqual(encoder.encode.call_count, 2)
