"""One shared text normaliser ("canon") for every verbatim check in the project.

canon(text) removes markdown emphasis asterisks, citation markers like [9] or [3, 4] (with the space
before them), and XML/HTML tags; applies Unicode NFC; and collapses whitespace runs to one space.
With fold=True it also folds curly quotes, dashes and minus signs to ASCII; callers record when
folding was needed, because it loosens the match.

canon_map(text) returns the canon string and, for each of its characters, the index of the raw
character it came from, so a quote found in canon text can be reported as raw offsets.
"""
from __future__ import annotations

import re
import unicodedata

# Citation markers, emphasis asterisks, and HTML/XML tags. A tag must start with a letter right after
# "<" or "</", so comparisons such as "p < 0.05 ... > 2-fold" are kept.
_REMOVE = re.compile(r"\s*\[\d+(?:\s*[,\u2013\-]\s*\d+)*\]|\*+|</?[A-Za-z][A-Za-z0-9:-]*(?:\s[^<>\n]{0,200})?/?>")
# Line-break and block tags stand for whitespace in rendered text: they become a space, not nothing.
_BLOCK_TAG = re.compile(r"</?(?:br|p|div|li|ul|ol|tr|td|th|table|h[1-6]|hr)\b[^<>\n]{0,200}/?>", re.I)
_FOLD = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'", "\u2032": "'",
    "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u2033": '"',
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-",
    "\u00a0": " ", "\u2009": " ", "\u202f": " ",
})
WORD_RE = re.compile(r"\S+")


def _nfc_with_map(text: str):
    """NFC text, plus for each of its characters the raw [start, end) of the combining sequence
    (a base character and the marks after it) it came from. (text, None, None) if already NFC."""
    if unicodedata.is_normalized("NFC", text):
        return text, None, None
    out: list[str] = []
    starts: list[int] = []
    ends: list[int] = []
    i, n = 0, len(text)
    while i < n:
        j = i + 1
        while j < n and unicodedata.combining(text[j]):
            j += 1
        for ch in unicodedata.normalize("NFC", text[i:j]):
            out.append(ch)
            starts.append(i)
            ends.append(j)
        i = j
    return "".join(out), starts, ends


def canon_spans(text: str, fold: bool = False) -> tuple[str, list[int], list[int]]:
    """Canon text, and for each canon character the raw [start, end) it came from. Exact even when
    the raw text is not NFC (a composed character maps back to its whole raw sequence)."""
    norm, nstart, nend = _nfc_with_map(text)
    removed = [0] * len(norm)               # 1: dropped; 2: dropped, and stands for whitespace
    for m in _REMOVE.finditer(norm):
        for i in range(m.start(), m.end()):
            removed[i] = 1
    for m in _BLOCK_TAG.finditer(norm):
        for i in range(m.start(), m.end()):
            removed[i] = 2
    out: list[str] = []
    st: list[int] = []
    pending_space = -1
    for i, ch in enumerate(norm):
        if removed[i] == 2:
            if out and pending_space < 0:
                pending_space = i
            continue
        if removed[i]:
            continue
        if fold:
            ch = ch.translate(_FOLD)
        if ch.isspace():
            if out and pending_space < 0:
                pending_space = i
            continue
        if pending_space >= 0:
            out.append(" ")
            st.append(pending_space)
            pending_space = -1
        out.append(ch)
        st.append(i)
    if nstart is None:
        return "".join(out), st, [k + 1 for k in st]
    return "".join(out), [nstart[k] for k in st], [nend[k] for k in st]


def canon_map(text: str, fold: bool = False) -> tuple[str, list[int]]:
    c, st, _ = canon_spans(text, fold)
    return c, st


def canon(text: str, fold: bool = False) -> str:
    return canon_map(text, fold)[0]


def words(text: str) -> list[str]:
    return WORD_RE.findall(text)


def _find_word(h: str, n: str, start: int = 0) -> int:
    """First index >= start where n occurs in h on word boundaries: a needle that begins (ends) with
    a letter or digit may not begin (end) inside a word, so 'significant' never matches inside
    'insignificant'."""
    i = h.find(n, start)
    while i >= 0:
        j = i + len(n)
        left_ok = not (n[0].isalnum() and i > 0 and h[i - 1].isalnum())
        right_ok = not (n[-1].isalnum() and j < len(h) and h[j].isalnum())
        # a number is a word too: never start or end inside 2.5, 1,248 or -3
        if n[-1].isdigit() and j + 1 < len(h) and h[j] in ".," and h[j + 1].isdigit():
            right_ok = False
        if n[0].isdigit() and i >= 2 and h[i - 1] in ".,-" and h[i - 2].isdigit():
            left_ok = False
        if left_ok and right_ok:
            return i
        i = h.find(n, i + 1)
    return -1


def locate(needle: str, haystack: str) -> tuple[str, int | None, int | None, bool]:
    """Find canon(needle) in canon(haystack), on word boundaries; exact canon first, then folded.

    Returns (status, raw_start, raw_end, folded); status is 'unique', 'ambiguous' or 'absent'.
    """
    for fold in (False, True):
        n = canon(needle, fold)
        if not n:
            return "absent", None, None, fold
        h, st, en = canon_spans(haystack, fold)
        first = _find_word(h, n)
        if first < 0:
            continue
        second = _find_word(h, n, first + 1)
        return ("unique" if second < 0 else "ambiguous"), st[first], en[first + len(n) - 1], fold
    return "absent", None, None, False


def find_unique(needle: str, haystack: str) -> tuple[str, int | None, bool]:
    """locate() without the end offset: (status, raw_start, folded)."""
    status, a, _, fold = locate(needle, haystack)
    return status, a, fold


_NUM_RE = re.compile(r"(?<![A-Za-z_\d.])-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")


_THIN_GROUP = re.compile(r"(?<=\d)[\u2009\u202f](?=\d{3}(?!\d))")   # 8\u2009515 -> 8515
_SUPER = str.maketrans("\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079\u207b", "0123456789-")
_SUPER_RUN = re.compile(r"[\u2070\u00b9\u00b2\u00b3\u2074-\u2079\u207b]+")
NUM_RE = _NUM_RE
FOLD_TABLE = _FOLD


def prepare_numbers(text: str) -> str:
    """Text as the number reader sees it: thin-space groups joined, superscripts as ^digits, folded."""
    t = _SUPER_RUN.sub(lambda m: "^" + m.group(0).translate(_SUPER), _THIN_GROUP.sub("", text))
    return t.translate(_FOLD)


def number_tokens(text: str) -> list[tuple[str, tuple[str, ...]]]:
    """(number as written with thousands commas dropped, its comma-separated parts or ()) per number.

    Thin-space digit groups are joined first; superscript exponents are read as numbers (10\u2079 ->
    10^9, giving 10 and 9); unicode minus -> '-'. Digits inside identifiers (SRR123, C4H7, P12345)
    are skipped by the look-behind on letters.
    """
    out = []
    for m in _NUM_RE.finditer(prepare_numbers(text)):
        s = m.group(0)
        if s.endswith("."):
            s = s[:-1]
        parts = tuple(s.split(",")) if "," in s else ()
        out.append((s.replace(",", ""), parts))
    return out


def numbers(text: str) -> list[str]:
    """Numbers as written, normalised: thousands commas dropped (see number_tokens)."""
    return [j for j, _ in number_tokens(text)]
