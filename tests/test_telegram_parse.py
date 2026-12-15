from pathlib import Path

from onm.defaults import DEFAULT_EXCLUDE_DOMAINS
from onm.telegram.parse import parse_channel_meta, parse_posts

FIXTURES = Path(__file__).parent / "fixtures" / "telegram"


def test_parse_fixture_channel_meta():
    html = (FIXTURES / "fixture_channel.html").read_text(encoding="utf-8")
    meta = parse_channel_meta(html, "fixture_channel")
    assert meta.kind == "channel_preview"
    assert "Fixture Channel" in meta.title
    assert "12.3K" in meta.subscribers
    assert any("allied_news" in h for h in meta.desc_links)


def test_parse_fixture_posts_entities():
    html = (FIXTURES / "fixture_channel.html").read_text(encoding="utf-8")
    posts = parse_posts(html, default_channel="fixture_channel", exclude_domains=DEFAULT_EXCLUDE_DOMAINS)
    assert len(posts) == 3
    by_id = {p.post_id: p for p in posts}

    p101 = by_id[101]
    assert "allied_news" in p101.mentions
    assert "side_group" in p101.mentions
    assert "alice_osint" in p101.mentions
    assert any(b.lower() == "archivehelperbot" for b in p101.bots)
    assert "example.com" in p101.domains
    assert "youtube.com" not in p101.domains  # excluded platform
    assert "fixture_channel" not in [m.lower() for m in p101.mentions]

    p102 = by_id[102]
    assert p102.forwarded_from and "source_channel" in p102.forwarded_from.lower()
    assert any(b.lower() == "alertbot" for b in p102.bots)
    assert "example.org" in p102.domains

    p103 = by_id[103]
    assert any(link.startswith("mailto:") for link in p103.links)
    assert not p103.mentions
