"""Near-duplicate README detection via word-shingle Jaccard similarity."""

from __future__ import annotations

import hashlib
import itertools
import re
from dataclasses import dataclass
from typing import Iterable


def normalize_readme(text: str) -> str:
    t = (text or "").lower()
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", t)
    t = re.sub(r"https?://\S+", " URL ", t)
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def shingles(text: str, k: int = 5) -> set[str]:
    words = text.split()
    if not words:
        return set()
    if len(words) < k:
        return {" ".join(words)}
    return {" ".join(words[i : i + k]) for i in range(len(words) - k + 1)}


@dataclass(frozen=True)
class ReadmePair:
    repo_a: str
    repo_b: str
    score: float
    exact: bool = False

    def to_dict(self) -> dict:
        return {
            "repo_a": self.repo_a,
            "repo_b": self.repo_b,
            "score": self.score,
            "exact": self.exact,
        }


def find_similar_readmes(
    docs: dict[str, str],
    *,
    threshold: float = 0.6,
    min_chars: int = 80,
    k: int = 5,
) -> list[ReadmePair]:
    """Return pairs with Jaccard(shingles) >= threshold, sorted by score desc."""
    norms: dict[str, str] = {}
    for name, text in docs.items():
        n = normalize_readme(text)
        if len(n) >= min_chars:
            norms[name] = n
    sh = {name: shingles(text, k=k) for name, text in norms.items()}
    exact_groups: dict[str, list[str]] = {}
    for name, text in norms.items():
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        exact_groups.setdefault(digest, []).append(name)

    pairs: list[ReadmePair] = []
    seen: set[tuple[str, str]] = set()
    for names in exact_groups.values():
        if len(names) < 2:
            continue
        for a, b in itertools.combinations(sorted(names), 2):
            key = (a, b)
            seen.add(key)
            pairs.append(ReadmePair(repo_a=a, repo_b=b, score=1.0, exact=True))

    for a, b in itertools.combinations(sorted(norms), 2):
        key = (a, b)
        if key in seen:
            continue
        inter = len(sh[a] & sh[b])
        union = len(sh[a] | sh[b])
        score = inter / union if union else 0.0
        if score >= threshold:
            pairs.append(ReadmePair(repo_a=a, repo_b=b, score=round(score, 4), exact=False))

    pairs.sort(key=lambda p: (-p.score, p.repo_a, p.repo_b))
    return pairs


def pairs_from_iterable(
    items: Iterable[tuple[str, str]],
    *,
    threshold: float = 0.6,
) -> list[ReadmePair]:
    return find_similar_readmes(dict(items), threshold=threshold)
