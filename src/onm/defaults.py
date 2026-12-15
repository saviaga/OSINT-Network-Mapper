"""Shared defaults and constants."""

from __future__ import annotations

USER_AGENT = (
    "osint-network-mapper/0.1 (+https://github.com/saviaga/osint-network-mapper; "
    "research; passive public GET only)"
)

DEFAULT_POST_LIMIT = 60
DEFAULT_DELAY_MIN = 0.8
DEFAULT_DELAY_MAX = 1.6
DEFAULT_MAX_RETRIES = 3
DEFAULT_README_SIMILARITY_THRESHOLD = 0.6
DEFAULT_SNOWBALL_HOPS = 0
DEFAULT_GITHUB_SEARCH_LIMIT = 30

# Handles that are noise when mentioned (not analytical targets).
MENTION_NOISE = frozenset({"everyone", "here", "durov", "telegram", "botfather"})

# Special t.me path prefixes that are not channel/user handles.
TG_PATH_SKIP = frozenset(
    {
        "s",
        "joinchat",
        "c",
        "share",
        "iv",
        "addstickers",
        "boost",
        "proxy",
        "socks",
        "login",
        "setlanguage",
        "addlist",
    }
)

# General platforms excluded from analytical domain nodes by default.
DEFAULT_EXCLUDE_DOMAINS = frozenset(
    {
        "x.com",
        "twitter.com",
        "t.co",
        "youtu.be",
        "youtube.com",
        "imgur.com",
        "i.imgur.com",
        "reddit.com",
        "drive.google.com",
        "play.google.com",
        "chromewebstore.google.com",
        "docs.google.com",
        "forms.gle",
        "google.com",
        "huggingface.co",
        "instagram.com",
        "facebook.com",
        "tiktok.com",
        "discord.com",
        "discord.gg",
        "linkedin.com",
        "medium.com",
        "img.shields.io",
        "github.io",
        "raw.githubusercontent.com",
        "github-readme-stats.vercel.app",
        "api.star-history.com",
        "apps.apple.com",
        "openrouter.ai",
        "platform.openai.com",
        "python.org",
        "signal.me",
        "wa.me",
        "ollama.com",
        "ollama.ai",
        "brew.sh",
        "git-scm.com",
        "opensource.org",
        "localhost",
        "t.me",
        "telegram.me",
        "telegram.dog",
    }
)

# Edge types compatible with saviaga/OpenCapture-OSINT Export graph, plus GitHub extras.
EDGE_TYPES = (
    "forwarded_from",
    "mentions",
    "links_domain",
    "links_bot",
    "readme_links",
    "readme_copy",
)

NODE_COLUMNS = ("Id", "Label", "type", "posts", "out_links", "group")
EDGE_COLUMNS = (
    "Source",
    "Target",
    "Type",
    "edge_type",
    "Weight",
    "first_seen",
    "last_seen",
    "evidence",
)

MANIFEST_COLUMNS = ("url", "fetched_at_utc", "sha256", "status", "path")
