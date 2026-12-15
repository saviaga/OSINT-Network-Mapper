"""URL / handle classification shared by Telegram and GitHub extractors."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import unquote, urlparse

from onm.defaults import MENTION_NOISE, TG_PATH_SKIP

HANDLE_RE = re.compile(r"(?<![\w/])@([A-Za-z][A-Za-z0-9_]{3,})")
URL_RE = re.compile(r"(?:https?://|www\.)[^\s\)\]\>\"'<`]+", re.IGNORECASE)
TME_BARE_RE = re.compile(r"(?<![\w/:.])(?:t\.me|telegram\.me)/([A-Za-z0-9_+]{4,})", re.IGNORECASE)
GITHUB_REPO_RE = re.compile(
    r"github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)", re.IGNORECASE
)


@dataclass(frozen=True)
class ClassifiedLink:
    kind: str  # tg | bot | domain | repo | platform | skip
    value: str
    raw_url: str = ""


def registrable_domain(hostname: str) -> str:
    """Best-effort registrable host (last two labels). No public-suffix list dependency."""
    host = unquote(hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    parts = [p for p in host.split(".") if p]
    if len(parts) <= 2:
        return ".".join(parts)
    # Keep common multi-part TLDs lightly; otherwise last two labels.
    multi = {"co.uk", "org.uk", "ac.uk", "com.au", "net.au", "co.jp"}
    last2 = ".".join(parts[-2:])
    if last2 in multi and len(parts) >= 3:
        return ".".join(parts[-3:])
    return last2


def normalize_url(href: str) -> str:
    href = (href or "").strip().rstrip(".,;)")
    if not href:
        return ""
    if href.startswith("//"):
        href = "https:" + href
    if "://" not in href and not href.lower().startswith(("mailto:", "tel:")):
        href = "http://" + href
    return href


def parse_telegram_path(href: str) -> Optional[tuple[str, bool]]:
    """Return (handle, is_bot) for t.me / telegram.me links, else None."""
    href = normalize_url(href)
    if not href or href.lower().startswith(("mailto:", "tel:")):
        return None
    try:
        u = urlparse(href)
    except ValueError:
        return None
    host = (u.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host not in ("t.me", "telegram.me", "telegram.dog"):
        return None
    parts = [p for p in u.path.split("/") if p]
    if not parts:
        return None
    if parts[0].lower() == "s" and len(parts) > 1:
        parts = parts[1:]
    head = parts[0]
    if head.startswith("+") or head.lower() in TG_PATH_SKIP:
        return None
    if not re.match(r"^[A-Za-z][A-Za-z0-9_]{3,}$", head):
        return None
    q = (u.query or "").lower()
    is_bot = head.lower().endswith("bot") or "start=" in q or "startapp" in q
    return head, is_bot


def classify_href(
    href: str,
    *,
    exclude_domains: set[str] | frozenset[str] | None = None,
) -> Optional[ClassifiedLink]:
    """Classify a URL into tg/bot/domain/repo/platform."""
    exclude_domains = exclude_domains or frozenset()
    href = normalize_url(href)
    if not href or href.lower().startswith(("mailto:", "tel:", "javascript:", "data:")):
        return None
    try:
        u = urlparse(href)
    except ValueError:
        return None
    host = (u.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    parts = [p for p in u.path.split("/") if p]

    tg = parse_telegram_path(href)
    if tg:
        handle, is_bot = tg
        if handle.lower() in MENTION_NOISE:
            return None
        return ClassifiedLink(
            kind="bot" if is_bot else "tg",
            value=handle,
            raw_url=href,
        )

    if host in ("github.com", "www.github.com"):
        if len(parts) >= 2:
            owner, repo = parts[0], parts[1]
            if repo.endswith(".git"):
                repo = repo[:-4]
            if owner.lower() not in ("settings", "orgs", "marketplace", "topics", "search"):
                return ClassifiedLink(
                    kind="repo",
                    value=f"{owner}/{repo}",
                    raw_url=href,
                )
        return None

    if not host or "." not in host:
        return None
    domain = registrable_domain(host)
    if not domain or domain in ("t.me", "telegram.me", "telegram.dog"):
        return None
    if domain in exclude_domains or host in exclude_domains:
        return ClassifiedLink(kind="platform", value=domain, raw_url=href)
    return ClassifiedLink(kind="domain", value=domain, raw_url=href)


def extract_urls_from_text(text: str) -> list[str]:
    found: list[str] = []
    for m in URL_RE.findall(text or ""):
        found.append(normalize_url(m))
    for m in TME_BARE_RE.findall(text or ""):
        found.append(f"https://t.me/{m}")
    return found


def extract_mentions(text: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for m in HANDLE_RE.findall(text or ""):
        key = m.lower()
        if key in MENTION_NOISE or key in seen:
            continue
        seen.add(key)
        out.append(m)
    return out


def extract_github_repos_from_text(text: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for owner, repo in GITHUB_REPO_RE.findall(text or ""):
        if repo.endswith(".git"):
            repo = repo[:-4]
        full = f"{owner}/{repo}"
        key = full.lower()
        if key in seen or owner.lower() == "user-attachments":
            continue
        seen.add(key)
        out.append(full)
    return out


def is_bot_handle(handle: str) -> bool:
    return bool(handle) and handle.lower().endswith("bot")
