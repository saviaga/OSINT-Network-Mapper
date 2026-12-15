"""Parse public Telegram channel preview HTML (t.me/s/<channel>)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional
from bs4 import BeautifulSoup

from onm.defaults import MENTION_NOISE
from onm.extract.links import (
    classify_href,
    extract_mentions,
    extract_urls_from_text,
    is_bot_handle,
    parse_telegram_path,
)


@dataclass
class TelegramPost:
    channel: str
    post_id: int
    post_url: str
    posted_at: str
    text: str
    forwarded_from: Optional[str]
    mentions: list[str] = field(default_factory=list)
    bots: list[str] = field(default_factory=list)
    domains: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    views: str = ""
    hrefs: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "channel": self.channel,
            "post_id": self.post_id,
            "post_url": self.post_url,
            "posted_at": self.posted_at,
            "text": self.text,
            "forwarded_from": self.forwarded_from,
            "mentions": self.mentions,
            "bots": self.bots,
            "domains": self.domains,
            "links": self.links,
            "views": self.views,
            "hrefs": self.hrefs,
        }


@dataclass
class ChannelMeta:
    handle: str
    title: str = ""
    description: str = ""
    subscribers: str = ""
    counters: list[str] = field(default_factory=list)
    desc_links: list[str] = field(default_factory=list)
    desc_mentions: list[str] = field(default_factory=list)
    kind: str = "unknown"  # channel_preview | contact_or_join_page | other

    def to_dict(self) -> dict[str, Any]:
        return {
            "handle": self.handle,
            "title": self.title,
            "description": self.description,
            "subscribers": self.subscribers,
            "counters": self.counters,
            "desc_links": self.desc_links,
            "desc_mentions": self.desc_mentions,
            "kind": self.kind,
        }


def _collapse(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def parse_channel_meta(html: str, handle: str) -> ChannelMeta:
    soup = BeautifulSoup(html, "html.parser")
    title_el = soup.select_one(".tgme_channel_info_header_title")
    page_title = soup.select_one(".tgme_page_title")
    desc_el = soup.select_one(".tgme_channel_info_description")
    counters = [_collapse(x.get_text(" ", strip=True)) for x in soup.select(".tgme_channel_info_counter")]
    subscribers = ""
    for c in soup.select(".tgme_channel_info_counter"):
        ctype = c.select_one(".counter_type")
        if ctype and "subscriber" in ctype.get_text(" ", strip=True).lower():
            val = c.select_one(".counter_value")
            subscribers = _collapse(val.get_text() if val else c.get_text(" ", strip=True))
            break
    if not subscribers and counters:
        subscribers = counters[0]

    posts = soup.select("div.tgme_widget_message[data-post]")
    if posts:
        kind = "channel_preview"
    elif soup.select_one(".tgme_page"):
        kind = "contact_or_join_page"
    else:
        kind = "other"

    title = ""
    if title_el:
        title = _collapse(title_el.get_text(" ", strip=True))
    elif page_title:
        title = _collapse(page_title.get_text(" ", strip=True))
    elif soup.title:
        title = _collapse(soup.title.get_text())

    desc = _collapse(desc_el.get_text(" ", strip=True)) if desc_el else ""
    desc_links = [a.get("href") for a in desc_el.select("a[href]")] if desc_el else []
    desc_mentions = extract_mentions(desc) if desc else []

    return ChannelMeta(
        handle=handle,
        title=title,
        description=desc,
        subscribers=subscribers,
        counters=counters,
        desc_links=[h for h in desc_links if h],
        desc_mentions=desc_mentions,
        kind=kind,
    )


def _forwarded_handle(msg) -> Optional[str]:
    fw = msg.select_one(".tgme_widget_message_forwarded_from")
    if fw is None:
        return None
    a = fw.find("a", href=True)
    if a and a.get("href"):
        parsed = parse_telegram_path(a["href"])
        if parsed:
            return parsed[0]
    name = fw.select_one(".tgme_widget_message_forwarded_from_name")
    text = _collapse(name.get_text(" ", strip=True) if name else fw.get_text(" ", strip=True))
    if text:
        return f"(forwarded, source unresolved: {text})"
    return "(forwarded, source unresolved)"


def _collect_hrefs(msg) -> tuple[list[str], str]:
    texts: list[str] = []
    hrefs: list[str] = []
    for tx in msg.select(".tgme_widget_message_text"):
        if "js-message_reply_text" in (tx.get("class") or []):
            continue
        if tx.find_parent(class_="tgme_widget_message_reply"):
            continue
        texts.append(tx.get_text(" "))
        for a in tx.select("a[href]"):
            hrefs.append(a["href"])
    text = _collapse(" ".join(texts))
    prev = msg.select_one("a.tgme_widget_message_link_preview")
    if prev is not None and prev.get("href"):
        hrefs.append(prev["href"])
    for a in msg.select(".tgme_widget_message_inline_button[href]"):
        hrefs.append(a["href"])
    for txx in texts:
        hrefs.extend(extract_urls_from_text(txx))
    # Dedupe preserving order
    seen: set[str] = set()
    uniq: list[str] = []
    for h in hrefs:
        if h and h not in seen:
            seen.add(h)
            uniq.append(h)
    return uniq, text


def enrich_post_entities(
    *,
    channel: str,
    text: str,
    hrefs: list[str],
    exclude_domains: set[str] | frozenset[str] | None = None,
) -> tuple[list[str], list[str], list[str], list[str]]:
    """Return mentions, bots, domains, links for a post."""
    channel_key = channel.lower().lstrip("@")
    mentions: list[str] = []
    bots: list[str] = []
    domains: list[str] = []
    links: list[str] = []
    mention_seen: set[str] = set()
    bot_seen: set[str] = set()
    domain_seen: set[str] = set()
    link_seen: set[str] = set()
    linked_handles: set[str] = set()

    def consider_handle(handle: str, as_bot: bool) -> None:
        key = handle.lower()
        if not key or key == channel_key or key in MENTION_NOISE:
            return
        if as_bot or is_bot_handle(handle):
            if key not in bot_seen:
                bot_seen.add(key)
                bots.append(handle)
            return
        if key not in mention_seen:
            mention_seen.add(key)
            mentions.append(handle)

    for href in hrefs:
        classified = classify_href(href, exclude_domains=exclude_domains)
        if classified is None:
            # mailto/tel still go to links
            low = href.lower()
            if low.startswith(("mailto:", "tel:")) and href not in link_seen:
                link_seen.add(href)
                links.append(href)
            continue
        if classified.kind in ("tg", "bot"):
            linked_handles.add(classified.value.lower())
            consider_handle(classified.value, classified.kind == "bot")
            continue
        if classified.kind == "domain":
            if classified.raw_url and classified.raw_url not in link_seen:
                link_seen.add(classified.raw_url)
                links.append(classified.raw_url)
            if classified.value not in domain_seen:
                domain_seen.add(classified.value)
                domains.append(classified.value)
            continue
        if classified.kind == "platform":
            if classified.raw_url and classified.raw_url not in link_seen:
                link_seen.add(classified.raw_url)
                links.append(classified.raw_url)
            continue
        if classified.kind == "repo" and classified.raw_url and classified.raw_url not in link_seen:
            link_seen.add(classified.raw_url)
            links.append(classified.raw_url)

    for m in extract_mentions(text):
        if m.lower() in linked_handles:
            continue
        consider_handle(m, is_bot_handle(m))

    return mentions, bots, domains, links


def parse_posts(
    html: str,
    *,
    default_channel: str = "",
    exclude_domains: set[str] | frozenset[str] | None = None,
) -> list[TelegramPost]:
    soup = BeautifulSoup(html, "html.parser")
    out: list[TelegramPost] = []
    for msg in soup.select("div.tgme_widget_message[data-post]"):
        data_post = msg.get("data-post") or ""
        parts = data_post.split("/")
        if len(parts) < 2:
            continue
        channel = parts[0] or default_channel
        try:
            post_id = int(parts[1])
        except ValueError:
            continue
        date_a = msg.select_one("a.tgme_widget_message_date[href]")
        time_el = date_a.select_one("time[datetime]") if date_a else msg.select_one("time[datetime]")
        posted_at = time_el.get("datetime", "") if time_el else ""
        post_url = date_a["href"] if date_a and date_a.get("href") else f"https://t.me/{channel}/{post_id}"
        hrefs, text = _collect_hrefs(msg)
        forwarded = _forwarded_handle(msg)
        mentions, bots, domains, links = enrich_post_entities(
            channel=channel,
            text=text,
            hrefs=hrefs,
            exclude_domains=exclude_domains,
        )
        views_el = msg.select_one(".tgme_widget_message_views")
        views = _collapse(views_el.get_text()) if views_el else ""
        out.append(
            TelegramPost(
                channel=channel,
                post_id=post_id,
                post_url=post_url,
                posted_at=posted_at,
                text=text,
                forwarded_from=forwarded,
                mentions=mentions,
                bots=bots,
                domains=domains,
                links=links,
                views=views,
                hrefs=hrefs,
            )
        )
    return out


def earliest_post_id(posts: list[TelegramPost]) -> Optional[int]:
    if not posts:
        return None
    return min(p.post_id for p in posts)
