from pathlib import Path

from onm.github.similarity import find_similar_readmes, normalize_readme

FIXTURES = Path(__file__).parent / "fixtures" / "github" / "readmes"


def test_near_duplicate_readmes():
    docs = {
        "example-org/brand-tool": (FIXTURES / "example-org__brand-tool.md").read_text(encoding="utf-8"),
        "alice-dev/brand-tool-fork": (FIXTURES / "alice-dev__brand-tool-fork.md").read_text(encoding="utf-8"),
    }
    pairs = find_similar_readmes(docs, threshold=0.6)
    assert pairs
    assert pairs[0].score >= 0.6
    names = {pairs[0].repo_a, pairs[0].repo_b}
    assert names == {"example-org/brand-tool", "alice-dev/brand-tool-fork"}


def test_normalize_strips_urls():
    t = normalize_readme("See https://example.com/foo and ![x](a.png) Hello World")
    assert "http" not in t
    assert "hello world" in t
