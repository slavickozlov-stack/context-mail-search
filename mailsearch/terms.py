"""Conservative Russian word families. No opaque substring matches."""

import re
from functools import lru_cache
from unicodedata import normalize

TOKEN = re.compile(r"[^\W_]+(?:[-‐‑–][^\W_]+)*")
FAMILIES = {
    "командировка": ("командировк", "а и е у ой ою ам ами ах"),
    "поездка": ("поездк", "а и е у ой ою ам ами ах"),
    "оплата": ("оплат", "а ы е у ой"),
    "счет": ("счет", "- а у ом е ов ам ами ах"),
    "договор": ("договор", "- а у ом е ы ов ам ами ах"),
    "поставка": ("поставк", "а и е у ой ам ами ах"),
    "отпуск": ("отпуск", "- а у ом е ов ам ами ах"),
}
FORMS = {
    stem + end.strip("-"): lemma for lemma, (stem, ends) in FAMILIES.items() for end in ends.split()
}
FORMS.update({"командировок": "командировка", "поездок": "поездка", "поставок": "поставка"})

# Each expression must match within a single passage.
ALIASES = {
    "командировка": (
        "служебная поездка",
        "служебную поездку",
        "служебной поездке",
        "деловая поездка",
        "командировочные",
        "суточные",
        "business trip",
    ),
    "оплата": ("перечислить средства", "платежное поручение", "оплатить", "payment"),
    "договор": ("контракт", "соглашение сторон", "contract"),
    "поставка": ("отгрузка", "доставка товара", "shipment"),
    "отпуск": ("дни отдыха", "annual leave"),
}
STOP = {
    "будет",
    "будут",
    "были",
    "было",
    "вложении",
    "добрый",
    "который",
    "можно",
    "направляю",
    "нужно",
    "перед",
    "письмо",
    "после",
    "приложение",
    "проект",
    "проекта",
    "проекту",
    "прошу",
    "работу",
    "работы",
    "сегодня",
    "согласовать",
    "спасибо",
    "также",
    "через",
    "этого",
}


@lru_cache(maxsize=1)
def _analyzer():
    try:
        from pymorphy3 import MorphAnalyzer
    except ImportError:
        return None
    return MorphAnalyzer()


@lru_cache(maxsize=32768)
def _lemma(word):
    # Keep identifiers, mixed alphabets and numbers intact.
    if word in FORMS:
        return FORMS[word]
    if re.fullmatch("[а-я]{3,48}", word) and (analyzer := _analyzer()):
        return analyzer.parse(word)[0].normal_form.replace("ё", "е")
    return word


def tokens(text):
    text = normalize("NFKC", text).casefold().replace("ё", "е")
    for match in TOKEN.finditer(text):
        word = re.sub("[‐‑–]", "-", match.group())
        yield _lemma(word)


def phrase(words):
    # Only tokenizer output reaches FTS, always quoted as a phrase.
    return '"' + " ".join(words) + '"'
