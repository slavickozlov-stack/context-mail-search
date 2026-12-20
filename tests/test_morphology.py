from importlib.util import find_spec
from unittest import TestCase, skipUnless

from mailsearch.terms import tokens


class MorphologyTest(TestCase):
    @skipUnless(find_spec("pymorphy3"), "install [ru]")
    def test_outside_manual_dictionary(self):
        self.assertEqual(list(tokens("Чертежами насосов")), ["чертеж", "насос"])

    def test_identifiers(self):
        self.assertEqual(list(tokens("АЭС-2006 U-235 ID2026")), ["аэс-2006", "u-235", "id2026"])
