from unittest import TestCase
from unittest.mock import Mock

from mailsearch import Hit
from mailsearch.ranking import fuse, rerank


class RankingTest(TestCase):
    def test_rrf_unique_and_zero_weight(self):
        a, b, c, d = [Hit(n, "direct", n, n) for n in "ABCD"]
        result = fuse([(1, [a, a, b, d]), (1, [c, b, a]), (0, [d])])
        self.assertEqual([x.source for x in result], list("ABCD"))
        self.assertAlmostEqual(result[0].score, 1 / 61 + 1 / 63)
        self.assertAlmostEqual(result[1].score, 2 / 62)
        self.assertEqual(fuse([(0, [a])]), [])

    def test_pair_scores_preserve_tail(self):
        model = Mock()
        model.score.return_value = [-1.0, 0.4]
        hits = [Hit(n, "direct", n, n) for n in "ABC"]
        result = rerank("word", hits, model, 2)
        self.assertEqual([x.source for x in result], list("BAC"))
        self.assertIsNone(result[2].pair_score)
