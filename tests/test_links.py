from onm.extract.links import classify_href, registrable_domain


def test_classify_bot_start_link():
    c = classify_href("https://t.me/ArchiveHelperBot?start=case42")
    assert c is not None
    assert c.kind == "bot"
    assert c.value == "ArchiveHelperBot"


def test_classify_domain_excludes_platform():
    c = classify_href("https://www.youtube.com/watch?v=1", exclude_domains={"youtube.com"})
    assert c is not None
    assert c.kind == "platform"


def test_registrable_domain():
    assert registrable_domain("www.news.example.org") == "example.org"
    assert registrable_domain("example.com") == "example.com"
