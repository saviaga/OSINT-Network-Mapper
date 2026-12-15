"""Collect public Telegram channel previews via logged-out HTTP GET."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Optional

from onm.defaults import DEFAULT_POST_LIMIT
from onm.evidence import EvidenceStore, utc_now_iso
from onm.http_client import HttpClient
from onm.telegram.parse import ChannelMeta, TelegramPost, parse_channel_meta, parse_posts

log = logging.getLogger(__name__)


@dataclass
class ChannelCollection:
    handle: str
    meta: ChannelMeta
    posts: dict[int, TelegramPost] = field(default_factory=dict)
    earliest_reached: bool = False
    first_post_date: str = ""
    pages_fetched: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "handle": self.handle,
            "meta": self.meta.to_dict(),
            "posts": {str(k): v.to_dict() for k, v in sorted(self.posts.items())},
            "earliest_reached": self.earliest_reached,
            "first_post_date": self.first_post_date,
            "pages_fetched": self.pages_fetched,
        }


def collect_channel(
    handle: str,
    *,
    client: HttpClient,
    evidence: EvidenceStore,
    post_limit: int = DEFAULT_POST_LIMIT,
    exclude_domains: set[str] | frozenset[str] | None = None,
    walk_history_for_first_date: bool = True,
    history_page_limit: int = 40,
) -> ChannelCollection:
    handle = handle.lstrip("@").strip()
    posts: dict[int, TelegramPost] = {}
    pages = 0

    url = f"https://t.me/s/{handle}"
    result = client.get(url)
    pages += 1
    evidence.save(
        url=url,
        content=result.content,
        status=result.status if not result.error else result.error,
        relative_path=f"tg/{handle}.p0.html",
        fetched_at=utc_now_iso(),
    )
    html = result.content.decode("utf-8", errors="ignore")
    meta = parse_channel_meta(html, handle)
    for p in parse_posts(html, default_channel=handle, exclude_domains=exclude_domains):
        posts[p.post_id] = p

    # Scroll back via ?before= until post_limit
    while posts and len(posts) < post_limit:
        before = min(posts)
        page_url = f"https://t.me/s/{handle}?before={before}"
        result = client.get(page_url)
        pages += 1
        evidence.save(
            url=page_url,
            content=result.content,
            status=result.status if not result.error else result.error,
            relative_path=f"tg/{handle}.p{pages - 1}.html",
            fetched_at=utc_now_iso(),
        )
        html = result.content.decode("utf-8", errors="ignore")
        batch = parse_posts(html, default_channel=handle, exclude_domains=exclude_domains)
        if not batch:
            break
        new = [p for p in batch if p.post_id not in posts]
        for p in batch:
            posts[p.post_id] = p
        if not new:
            break

    # Trim to most recent post_limit by id
    if len(posts) > post_limit:
        keep = sorted(posts)[-post_limit:]
        posts = {i: posts[i] for i in keep}

    earliest_reached = False
    first_post_date = ""
    if walk_history_for_first_date and posts and meta.kind == "channel_preview":
        hist_posts = dict(posts)
        guard = 0
        while hist_posts and min(hist_posts) > 1 and guard < history_page_limit:
            before = min(hist_posts)
            page_url = f"https://t.me/s/{handle}?before={before}"
            result = client.get(page_url)
            guard += 1
            evidence.save(
                url=page_url,
                content=result.content,
                status=result.status if not result.error else result.error,
                relative_path=f"tg/{handle}.hist{guard - 1}.html",
                fetched_at=utc_now_iso(),
            )
            html = result.content.decode("utf-8", errors="ignore")
            batch = parse_posts(html, default_channel=handle, exclude_domains=exclude_domains)
            new = [p for p in batch if p.post_id not in hist_posts]
            if not new:
                earliest_reached = True
                break
            for p in batch:
                hist_posts[p.post_id] = p
        if hist_posts and min(hist_posts) <= 1:
            earliest_reached = True
        dated = sorted(
            (p.posted_at for p in hist_posts.values() if p.posted_at),
        )
        if dated:
            first_post_date = dated[0]

    return ChannelCollection(
        handle=handle,
        meta=meta,
        posts=posts,
        earliest_reached=earliest_reached,
        first_post_date=first_post_date,
        pages_fetched=pages,
    )


def discover_handles_from_collection(
    collection: ChannelCollection,
    *,
    known: set[str],
) -> set[str]:
    """Return new channel/handle candidates for snowball (excludes bots)."""
    found: set[str] = set()
    own = collection.handle.lower()
    for p in collection.posts.values():
        if p.forwarded_from and not p.forwarded_from.startswith("("):
            h = p.forwarded_from.lstrip("@")
            if h.lower() != own and h.lower() not in known:
                found.add(h)
        for m in p.mentions:
            if m.lower() != own and not m.lower().endswith("bot") and m.lower() not in known:
                found.add(m)
    for href in collection.meta.desc_links:
        from onm.extract.links import parse_telegram_path

        parsed = parse_telegram_path(href)
        if parsed and not parsed[1] and parsed[0].lower() != own:
            found.add(parsed[0])
    return found
