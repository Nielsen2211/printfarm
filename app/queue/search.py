"""Library search: forgiving word search over file names, notes, folders, tags and slicer data.

Pure functions, no database. ``Library`` stores ``index_text(...)`` per file and calls ``Matcher`` at query time.

- Case and accents don't matter (``Krog`` = ``krog``, ``å`` = ``a``, ``ø`` = ``o``, ``æ`` = ``ae``).
- Every word must match somewhere, in any order: ``krog stor`` finds "Stor krog til jakker".
- A word matches the start of a word or any part of the text (``krog`` finds "Vægkrog").
- Small typos are forgiven: one wrong, missing, extra or swapped letter in words of 4–5 letters, two from 6 letters,
  also inside compound words (``holdr`` finds "Kabelholder").
- ``-word`` leaves out files that contain the word.
- Name matches rank above matches in notes, folder or tags.
"""
from __future__ import annotations

import re
import unicodedata

SEP = " \x1f "                  # between the name part and the rest of an index text
_SPECIAL = str.maketrans({"æ": "ae", "ø": "o", "ß": "ss", "œ": "oe", "ł": "l", "đ": "d"})
_WORD = re.compile(r"[a-z0-9]+")
_SPLIT = re.compile(r"[a-z]+|[0-9]+")


def normalize(s: str) -> str:
    """Lowercase, no accents, punctuation as spaces."""
    s = (s or "").lower().translate(_SPECIAL)
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    return " ".join(_WORD.findall(s))


def words(text: str) -> list[str]:
    """Words of a normalized text, plus the letter and number parts of mixed words ("m3x20" -> m, 3, x, 20)."""
    out: list[str] = []
    for w in text.split():
        out.append(w)
        parts = _SPLIT.findall(w)
        if len(parts) > 1:
            out.extend(parts)
    return out


def index_text(name: str, *rest: str) -> str:
    return normalize(name) + SEP + " ".join(normalize(x) for x in rest if x)


def allowed_typos(term: str) -> int:
    n = len(term)
    return 0 if n < 4 else 1 if n < 6 else 2


def distance(a: str, b: str, limit: int) -> int:
    """Damerau-Levenshtein (with adjacent swaps) distance, or limit+1 when it is larger than ``limit``."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2: list[int] | None = None
    prev = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        best = cur[0]
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            v = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if prev2 is not None and i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                v = min(v, prev2[j - 2] + 1)
            cur[j] = v
            best = min(best, v)
        if best > limit:
            return limit + 1
        prev2, prev = prev, cur
    return prev[-1]


def parse_query(q: str) -> tuple[list[str], list[str]]:
    """``krog -stor "m3"`` -> (["krog", "m3"], ["stor"])."""
    want, without = [], []
    for raw in (q or "").split():
        neg = raw.startswith("-") and len(raw) > 1
        for w in normalize(raw[1:] if neg else raw).split():
            (without if neg else want).append(w)
    return want, without


class Matcher:
    """Scores index texts against one query. Build once per search; ``score()`` per file (None = no match)."""

    def __init__(self, q: str, vocabulary: set[str]):
        self.want, self.without = parse_query(q)
        self.phrase = " ".join(self.want)
        # For each wanted word: the vocabulary words it matches with a typo (worked out once, not per file).
        self.fuzzy: list[set[str]] = []
        for term in self.want:
            k = allowed_typos(term)
            near: set[str] = set()
            if k:
                letters = set(term)
                for w in vocabulary:
                    if len(w) < 3:
                        continue
                    if distance(term, w, k) <= k:
                        near.add(w)
                    elif len(term) >= 5 and len(w) > len(term) and len(letters & set(w)) >= len(letters) - k:
                        # part of a longer (compound) word: "holdr" finds "kabelholder"
                        n = len(term)
                        if any(distance(term, w[i:i + m], k) <= k
                               for i in range(len(w) - n + 2) for m in (n - 1, n, n + 1) if i + m <= len(w)):
                            near.add(w)
            self.fuzzy.append(near)

    @property
    def empty(self) -> bool:
        return not self.want and not self.without

    def score(self, text: str) -> float | None:
        name, _, rest = text.partition(SEP)
        full = name + " " + rest
        for w in self.without:
            if w in full:
                return None
        if not self.want:
            return 0.0
        name_words = set(words(name))
        rest_words = set(words(rest))
        total = 0.0
        for term, near in zip(self.want, self.fuzzy):
            if (" " + name).find(" " + term) >= 0:
                total += 10                 # start of a word in the name
            elif term in name:
                total += 7
            elif (" " + rest).find(" " + term) >= 0:
                total += 5
            elif term in rest:
                total += 4
            elif near & name_words:
                total += 3
            elif near & rest_words:
                total += 1.5
            else:
                return None
        if name == self.phrase:
            total += 25
        elif name.startswith(self.phrase):
            total += 12
        elif self.phrase in name:
            total += 6
        return total
