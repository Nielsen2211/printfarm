"""Order the results of all sites as one list, by how well the title fits the search.

The sites are loose: MakerWorld answers "mikita" with Hatsune Miku, and Makeronline can answer with models that have
nothing to do with the words. So every title is scored with the library's forgiving word search (``queue/search.py``:
any order, small typos forgiven). Titles that fit come first, best first; the rest go to a second list the page shows
folded as "Less close". Ties keep the sites mixed, and a result with a picture goes before one without.

``suggest()`` offers "Did you mean …?" when a search word is rare in the titles but a word one or two letters away is
common ("mikita" -> "makita").
"""
from __future__ import annotations

from collections import Counter

from ..queue.search import Matcher, allowed_typos, distance, index_text, normalize, parse_query, words


def rank(hits: list[dict], query: str) -> tuple[list[dict], list[dict]]:
    """(close, less close). ``hits`` is already mixed site by site; that order breaks ties."""
    vocab: set[str] = set()
    for h in hits:
        vocab.update(words(normalize(h.get("name", ""))))
    m = Matcher(query, vocab)
    close, rest = [], []
    for pos, h in enumerate(hits):
        s = m.score(index_text(h.get("name", ""), h.get("author", "")))
        h["score"] = round(s, 1) if s is not None else 0
        (close if s is not None else rest).append((pos, h))
    pic = lambda h: 0 if h.get("thumbnail") else 1
    close.sort(key=lambda x: (-x[1]["score"], pic(x[1]), x[0]))
    rest.sort(key=lambda x: (pic(x[1]), x[0]))
    return [h for _, h in close], [h for _, h in rest]


def suggest(hits: list[dict], query: str) -> str:
    """A better spelled query, or "" when the words look right."""
    want, _ = parse_query(query)
    if not want:
        return ""
    counts = Counter(w for h in hits for w in set(words(normalize(h.get("name", "")))))
    out, changed = [], False
    for term in want:
        k = allowed_typos(term)
        best = term
        if k:
            near = [(c, w) for w, c in counts.items() if w != term and len(w) >= 3 and distance(term, w, k) <= k]
            if near:
                c, w = max(near)
                if c >= 2 and c > counts.get(term, 0):
                    best, changed = w, True
        out.append(best)
    return " ".join(out) if changed else ""
