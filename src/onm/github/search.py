"""GitHub public API search and repo metadata (README only — never clone/code)."""

from __future__ import annotations

import base64
import logging
import os
from dataclasses import dataclass, field
from typing import Any, Optional

from onm.defaults import DEFAULT_GITHUB_SEARCH_LIMIT, DEFAULT_EXCLUDE_DOMAINS
from onm.evidence import EvidenceStore, utc_now_iso
from onm.extract.links import (
    classify_href,
    extract_github_repos_from_text,
    extract_mentions,
    extract_urls_from_text,
    is_bot_handle,
)
from onm.http_client import HttpClient

log = logging.getLogger(__name__)


@dataclass
class GitHubRepo:
    full_name: str
    owner: str
    owner_type: str  # User | Organization
    description: str = ""
    stars: int = 0
    forks: int = 0
    created_at: str = ""
    pushed_at: str = ""
    html_url: str = ""
    readme_text: str = ""
    telegram_links: list[str] = field(default_factory=list)
    bot_links: list[str] = field(default_factory=list)
    domains: list[str] = field(default_factory=list)
    repo_refs: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "full_name": self.full_name,
            "owner": self.owner,
            "owner_type": self.owner_type,
            "description": self.description,
            "stars": self.stars,
            "forks": self.forks,
            "created_at": self.created_at,
            "pushed_at": self.pushed_at,
            "html_url": self.html_url,
            "readme_len": len(self.readme_text),
            "telegram_links": self.telegram_links,
            "bot_links": self.bot_links,
            "domains": self.domains,
            "repo_refs": self.repo_refs,
        }


def _auth_headers() -> dict[str, str]:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
        # Never log the token
    return headers


def search_repositories(
    term: str,
    *,
    client: HttpClient,
    evidence: EvidenceStore,
    limit: int = DEFAULT_GITHUB_SEARCH_LIMIT,
) -> list[dict[str, Any]]:
    """Search public repos by name/description/README via GitHub Search API."""
    if not term.strip():
        return []
    # Qualifier searches name, description, and README content.
    q = f"{term} in:name,description,readme"
    url = f"https://api.github.com/search/repositories?q={requests_quote(q)}&per_page={min(limit, 100)}&sort=stars&order=desc"
    result = client.get(url, headers=_auth_headers(), skip_robots=True)
    evidence.save(
        url=url.split("?")[0] + f"?q=<redacted_term>&per_page={min(limit, 100)}",
        content=result.content,
        status=result.status if not result.error else result.error,
        relative_path="github/search.json",
        fetched_at=utc_now_iso(),
    )
    if result.status != 200 or not result.content:
        log.warning("GitHub search failed: status=%s error=%s", result.status, result.error)
        return []
    import json

    data = json.loads(result.content.decode("utf-8", errors="ignore"))
    items = data.get("items") or []
    return items[:limit]


def requests_quote(s: str) -> str:
    from urllib.parse import quote

    return quote(s, safe="")


def fetch_repo(
    full_name: str,
    *,
    client: HttpClient,
    evidence: EvidenceStore,
    exclude_domains: set[str] | frozenset[str] | None = None,
    include_readme: bool = True,
    prefetched: Optional[dict[str, Any]] = None,
) -> GitHubRepo:
    exclude_domains = set(exclude_domains or DEFAULT_EXCLUDE_DOMAINS)
    owner, _, repo = full_name.partition("/")
    meta = prefetched
    if meta is None:
        url = f"https://api.github.com/repos/{owner}/{repo}"
        result = client.get(url, headers=_auth_headers(), skip_robots=True)
        safe = full_name.replace("/", "__")
        evidence.save(
            url=url,
            content=result.content,
            status=result.status if not result.error else result.error,
            relative_path=f"github/repos/{safe}.json",
            fetched_at=utc_now_iso(),
        )
        import json

        meta = json.loads(result.content.decode("utf-8", errors="ignore")) if result.content else {}

    owner_obj = meta.get("owner") or {}
    gh = GitHubRepo(
        full_name=meta.get("full_name") or full_name,
        owner=owner_obj.get("login") or owner,
        owner_type=owner_obj.get("type") or "User",
        description=meta.get("description") or "",
        stars=int(meta.get("stargazers_count") or 0),
        forks=int(meta.get("forks_count") or 0),
        created_at=meta.get("created_at") or "",
        pushed_at=meta.get("pushed_at") or "",
        html_url=meta.get("html_url") or f"https://github.com/{full_name}",
    )

    if include_readme:
        readme_url = f"https://api.github.com/repos/{owner}/{repo}/readme"
        result = client.get(readme_url, headers=_auth_headers(), skip_robots=True)
        safe = full_name.replace("/", "__")
        evidence.save(
            url=readme_url,
            content=result.content,
            status=result.status if not result.error else result.error,
            relative_path=f"github/readmes/{safe}.json",
            fetched_at=utc_now_iso(),
        )
        text = ""
        if result.status == 200 and result.content:
            import json

            payload = json.loads(result.content.decode("utf-8", errors="ignore"))
            content_b64 = payload.get("content") or ""
            try:
                text = base64.b64decode(content_b64).decode("utf-8", errors="ignore")
            except Exception:  # noqa: BLE001
                text = ""
            # Also store decoded README for similarity / review (metadata only path).
            evidence.save(
                url=f"https://github.com/{full_name}#readme",
                content=text.encode("utf-8"),
                status=200,
                relative_path=f"github/readmes/{safe}.md",
                fetched_at=utc_now_iso(),
            )
        gh.readme_text = text
        _extract_readme_links(gh, exclude_domains)

    # Description may also mention Telegram
    for href in extract_urls_from_text(gh.description):
        c = classify_href(href, exclude_domains=exclude_domains)
        if c and c.kind == "tg" and c.value not in gh.telegram_links:
            gh.telegram_links.append(c.value)
        if c and c.kind == "bot" and c.value not in gh.bot_links:
            gh.bot_links.append(c.value)

    return gh


def _extract_readme_links(gh: GitHubRepo, exclude_domains: set[str]) -> None:
    text = gh.readme_text or ""
    urls = extract_urls_from_text(text)
    tg: list[str] = []
    bots: list[str] = []
    doms: list[str] = []
    seen_tg: set[str] = set()
    seen_bot: set[str] = set()
    seen_dom: set[str] = set()
    for href in urls:
        c = classify_href(href, exclude_domains=exclude_domains)
        if not c:
            continue
        if c.kind == "tg":
            key = c.value.lower()
            if key not in seen_tg:
                seen_tg.add(key)
                tg.append(c.value)
        elif c.kind == "bot":
            key = c.value.lower()
            if key not in seen_bot:
                seen_bot.add(key)
                bots.append(c.value)
        elif c.kind == "domain":
            if c.value not in seen_dom:
                seen_dom.add(c.value)
                doms.append(c.value)
    for m in extract_mentions(text):
        key = m.lower()
        if is_bot_handle(m):
            if key not in seen_bot:
                seen_bot.add(key)
                bots.append(m)
        elif key not in seen_tg:
            seen_tg.add(key)
            tg.append(m)
    gh.telegram_links = tg
    gh.bot_links = bots
    gh.domains = doms
    gh.repo_refs = [
        r for r in extract_github_repos_from_text(text) if r.lower() != gh.full_name.lower()
    ]
