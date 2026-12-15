"""End-to-end collect → extract → graph pipeline."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

from onm.defaults import (
    DEFAULT_EXCLUDE_DOMAINS,
    DEFAULT_GITHUB_SEARCH_LIMIT,
    DEFAULT_POST_LIMIT,
    DEFAULT_README_SIMILARITY_THRESHOLD,
    DEFAULT_SNOWBALL_HOPS,
)
from onm.evidence import EvidenceStore, utc_now_iso, write_run_log
from onm.github.search import fetch_repo, search_repositories
from onm.github.similarity import find_similar_readmes
from onm.graph.build import (
    GraphBuilder,
    write_anonymization_key,
    write_edges_csv,
    write_gexf,
    write_nodes_csv,
)
from onm.http_client import HttpClient
from onm.telegram.collect import collect_channel, discover_handles_from_collection

log = logging.getLogger(__name__)


@dataclass
class RunConfig:
    term: str = ""
    telegram_seeds: list[str] = field(default_factory=list)
    github_seeds: list[str] = field(default_factory=list)
    output_dir: str = "output"
    post_limit: int = DEFAULT_POST_LIMIT
    hops: int = DEFAULT_SNOWBALL_HOPS
    github_search_limit: int = DEFAULT_GITHUB_SEARCH_LIMIT
    delay_min: float = 0.8
    delay_max: float = 1.6
    max_retries: int = 3
    respect_robots: bool = True
    exclude_domains: list[str] = field(default_factory=lambda: sorted(DEFAULT_EXCLUDE_DOMAINS))
    watchdog: list[str] = field(default_factory=list)
    defang: bool = False
    anonymize: bool = False
    exclude_watchdog_edges: bool = True
    readme_similarity_threshold: float = DEFAULT_README_SIMILARITY_THRESHOLD
    walk_history: bool = True
    skip_github_search: bool = False
    dry_run_fixtures: Optional[str] = None  # path to fixture bundle for offline runs

    def to_public_dict(self) -> dict[str, Any]:
        d = asdict(self)
        # Never persist secrets; GITHUB_TOKEN is env-only and not in config.
        return d


def _read_list_file(path: Path) -> list[str]:
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        lines.append(line.lstrip("@"))
    return lines


def load_config_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def run_pipeline(cfg: RunConfig) -> dict[str, Any]:
    started = utc_now_iso()
    out = Path(cfg.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    evidence = EvidenceStore(out)
    exclude = set(cfg.exclude_domains) | set(DEFAULT_EXCLUDE_DOMAINS)

    client = HttpClient(
        delay_min=cfg.delay_min,
        delay_max=cfg.delay_max,
        max_retries=cfg.max_retries,
        respect_robots=cfg.respect_robots,
    )

    telegram_data: dict[str, Any] = {}
    github_data: dict[str, Any] = {}
    readme_pairs: list[dict[str, Any]] = []

    if cfg.dry_run_fixtures:
        return _run_from_fixtures(cfg, Path(cfg.dry_run_fixtures), started)

    # --- Telegram ---
    seeds = [s.lstrip("@") for s in cfg.telegram_seeds]
    queue: list[tuple[str, int]] = [(h, 0) for h in seeds]
    seen: set[str] = set()
    while queue:
        handle, depth = queue.pop(0)
        key = handle.lower()
        if key in seen:
            continue
        seen.add(key)
        log.info("Collecting Telegram channel @%s (hop %s)", handle, depth)
        coll = collect_channel(
            handle,
            client=client,
            evidence=evidence,
            post_limit=cfg.post_limit,
            exclude_domains=exclude,
            walk_history_for_first_date=cfg.walk_history,
        )
        telegram_data[handle] = coll.to_dict()
        if depth < cfg.hops:
            for nxt in discover_handles_from_collection(coll, known=seen):
                queue.append((nxt, depth + 1))

    # --- GitHub ---
    repo_names: list[str] = list(cfg.github_seeds)
    if cfg.term and not cfg.skip_github_search:
        log.info("Searching GitHub for %r", cfg.term)
        items = search_repositories(
            cfg.term,
            client=client,
            evidence=evidence,
            limit=cfg.github_search_limit,
        )
        for it in items:
            fn = it.get("full_name")
            if fn and fn not in repo_names:
                repo_names.append(fn)

    # Also pull Telegram→GitHub links found in posts
    for coll in telegram_data.values():
        for p in (coll.get("posts") or {}).values():
            for href in p.get("hrefs") or []:
                from onm.extract.links import classify_href

                c = classify_href(href, exclude_domains=exclude)
                if c and c.kind == "repo" and c.value not in repo_names:
                    repo_names.append(c.value)

    readmes: dict[str, str] = {}
    created: dict[str, str] = {}
    for full_name in repo_names:
        log.info("Fetching GitHub repo %s (metadata + README only)", full_name)
        repo = fetch_repo(
            full_name,
            client=client,
            evidence=evidence,
            exclude_domains=exclude,
            include_readme=True,
        )
        github_data[full_name] = repo.to_dict()
        if repo.readme_text:
            readmes[full_name] = repo.readme_text
        created[full_name] = repo.created_at
        # Snowball Telegram from README
        if cfg.hops > 0:
            for t in repo.telegram_links:
                if t.lower() not in seen:
                    queue_extra = collect_channel(
                        t,
                        client=client,
                        evidence=evidence,
                        post_limit=cfg.post_limit,
                        exclude_domains=exclude,
                        walk_history_for_first_date=False,
                    )
                    telegram_data[t] = queue_extra.to_dict()
                    seen.add(t.lower())

    pairs = find_similar_readmes(readmes, threshold=cfg.readme_similarity_threshold)
    readme_pairs = [p.to_dict() for p in pairs]

    # Persist extracted JSON
    (out / "telegram.json").write_text(json.dumps(telegram_data, indent=2) + "\n", encoding="utf-8")
    (out / "github.json").write_text(json.dumps(github_data, indent=2) + "\n", encoding="utf-8")
    (out / "readme_pairs.json").write_text(json.dumps(readme_pairs, indent=2) + "\n", encoding="utf-8")

    node_rows, edge_rows, anon_key = _build_graph(
        cfg,
        telegram_data=telegram_data,
        github_data=github_data,
        readme_pairs=readme_pairs,
        created=created,
        exclude=exclude,
    )
    _write_graph_outputs(out, node_rows, edge_rows, anon_key, cfg.anonymize)

    counts = {
        "telegram_channels": len(telegram_data),
        "github_repos": len(github_data),
        "readme_pairs": len(readme_pairs),
        "nodes": len(node_rows),
        "edges": len(edge_rows),
        "manifest_entries": evidence.count,
    }
    write_run_log(
        out / "run_log.json",
        args=cfg.to_public_dict(),
        counts=counts,
        started_at=started,
    )
    return counts


def _run_from_fixtures(cfg: RunConfig, fixture_dir: Path, started: str) -> dict[str, Any]:
    """Offline path used by tests / dry-run: parse fixtures, no network."""
    out = Path(cfg.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    evidence = EvidenceStore(out)
    exclude = set(cfg.exclude_domains) | set(DEFAULT_EXCLUDE_DOMAINS)

    from onm.telegram.parse import parse_channel_meta, parse_posts

    telegram_data: dict[str, Any] = {}
    tg_dir = fixture_dir / "telegram"
    if tg_dir.exists():
        for html_path in sorted(tg_dir.glob("*.html")):
            handle = html_path.stem.split(".")[0]
            html = html_path.read_text(encoding="utf-8", errors="ignore")
            evidence.save(
                url=f"https://t.me/s/{handle}",
                content=html.encode("utf-8"),
                status=200,
                relative_path=f"tg/{html_path.name}",
            )
            meta = parse_channel_meta(html, handle)
            posts = {
                p.post_id: p.to_dict()
                for p in parse_posts(html, default_channel=handle, exclude_domains=exclude)
            }
            # Merge multi-page fixtures: handle.p0.html, handle.p1.html
            base = handle.split(".p")[0] if ".p" in html_path.stem else handle
            if html_path.stem != base and ".p" in html_path.stem:
                base = html_path.stem.rsplit(".p", 1)[0]
            bucket = telegram_data.setdefault(
                base,
                {
                    "handle": base,
                    "meta": meta.to_dict(),
                    "posts": {},
                    "earliest_reached": False,
                    "first_post_date": "",
                    "pages_fetched": 0,
                },
            )
            if meta.kind == "channel_preview":
                bucket["meta"] = meta.to_dict()
            for pid, pdata in posts.items():
                bucket["posts"][str(pid)] = pdata
            bucket["pages_fetched"] = int(bucket.get("pages_fetched") or 0) + 1
            dated = sorted(p["posted_at"] for p in bucket["posts"].values() if p.get("posted_at"))
            if dated:
                bucket["first_post_date"] = dated[0]

    github_data: dict[str, Any] = {}
    readmes: dict[str, str] = {}
    created: dict[str, str] = {}
    gh_meta = fixture_dir / "github" / "repos.json"
    if gh_meta.exists():
        repos = json.loads(gh_meta.read_text(encoding="utf-8"))
        for repo in repos:
            full_name = repo["full_name"]
            readme_path = fixture_dir / "github" / "readmes" / (full_name.replace("/", "__") + ".md")
            text = readme_path.read_text(encoding="utf-8") if readme_path.exists() else ""
            evidence.save(
                url=f"https://github.com/{full_name}#readme",
                content=text.encode("utf-8"),
                status=200,
                relative_path=f"github/readmes/{full_name.replace('/', '__')}.md",
            )
            from onm.github.search import GitHubRepo, _extract_readme_links

            gh = GitHubRepo(
                full_name=full_name,
                owner=repo.get("owner") or full_name.split("/")[0],
                owner_type=repo.get("owner_type") or "User",
                description=repo.get("description") or "",
                stars=int(repo.get("stars") or 0),
                forks=int(repo.get("forks") or 0),
                created_at=repo.get("created_at") or "",
                pushed_at=repo.get("pushed_at") or "",
                html_url=repo.get("html_url") or f"https://github.com/{full_name}",
                readme_text=text,
            )
            _extract_readme_links(gh, exclude)
            github_data[full_name] = gh.to_dict()
            if text:
                readmes[full_name] = text
            created[full_name] = gh.created_at

    pairs = find_similar_readmes(readmes, threshold=cfg.readme_similarity_threshold)
    readme_pairs = [p.to_dict() for p in pairs]

    (out / "telegram.json").write_text(json.dumps(telegram_data, indent=2) + "\n", encoding="utf-8")
    (out / "github.json").write_text(json.dumps(github_data, indent=2) + "\n", encoding="utf-8")
    (out / "readme_pairs.json").write_text(json.dumps(readme_pairs, indent=2) + "\n", encoding="utf-8")

    node_rows, edge_rows, anon_key = _build_graph(
        cfg,
        telegram_data=telegram_data,
        github_data=github_data,
        readme_pairs=readme_pairs,
        created=created,
        exclude=exclude,
    )
    _write_graph_outputs(out, node_rows, edge_rows, anon_key, cfg.anonymize)

    counts = {
        "telegram_channels": len(telegram_data),
        "github_repos": len(github_data),
        "readme_pairs": len(readme_pairs),
        "nodes": len(node_rows),
        "edges": len(edge_rows),
        "manifest_entries": evidence.count,
        "mode": "fixtures",
    }
    write_run_log(
        out / "run_log.json",
        args=cfg.to_public_dict(),
        counts=counts,
        started_at=started,
    )
    return counts


def _build_graph(
    cfg: RunConfig,
    *,
    telegram_data: dict[str, Any],
    github_data: dict[str, Any],
    readme_pairs: list[dict[str, Any]],
    created: dict[str, str],
    exclude: set[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, str]]]:
    builder = GraphBuilder(
        exclude_domains=exclude,
        watchdog_channels={w.lstrip("@").lower() for w in cfg.watchdog},
        defang=cfg.defang,
        anonymize=cfg.anonymize,
        exclude_watchdog_edges=cfg.exclude_watchdog_edges,
    )
    for coll in telegram_data.values():
        builder.ingest_telegram_channel(coll)
    for repo in github_data.values():
        builder.ingest_github_repo(repo)
    builder.ingest_readme_pairs(readme_pairs, repo_created=created)
    node_rows, edge_rows = builder.finalize()
    return node_rows, edge_rows, builder.anon_key


def _write_graph_outputs(
    out: Path,
    node_rows: list[dict[str, Any]],
    edge_rows: list[dict[str, Any]],
    anon_key: list[dict[str, str]],
    anonymize: bool,
) -> None:
    write_nodes_csv(out / "nodes.csv", node_rows)
    write_edges_csv(out / "edges.csv", edge_rows)
    write_gexf(out / "graph.gexf", node_rows, edge_rows)
    if anonymize and anon_key:
        key_path = out / "PRIVATE_anonymization_key.csv"
        write_anonymization_key(key_path, anon_key)
        log.warning(
            "Wrote %s — contains deanonymization mapping; do NOT publish this file.",
            key_path,
        )


def build_graph_from_output_dir(
    input_dir: Path,
    *,
    output_dir: Optional[Path] = None,
    defang: bool = False,
    anonymize: bool = False,
    watchdog: Optional[list[str]] = None,
    exclude_domains: Optional[list[str]] = None,
    exclude_watchdog_edges: bool = True,
    readme_similarity_threshold: float = DEFAULT_README_SIMILARITY_THRESHOLD,
) -> dict[str, Any]:
    """Rebuild graph artifacts from previously collected telegram.json / github.json."""
    input_dir = Path(input_dir)
    output_dir = Path(output_dir or input_dir)
    telegram_data = json.loads((input_dir / "telegram.json").read_text(encoding="utf-8"))
    github_data = json.loads((input_dir / "github.json").read_text(encoding="utf-8"))
    pairs_path = input_dir / "readme_pairs.json"
    if pairs_path.exists():
        readme_pairs = json.loads(pairs_path.read_text(encoding="utf-8"))
    else:
        # Recompute from stored README files if present
        readmes = {}
        raw = input_dir / "raw" / "github" / "readmes"
        if raw.exists():
            for p in raw.glob("*.md"):
                name = p.stem.replace("__", "/")
                readmes[name] = p.read_text(encoding="utf-8", errors="ignore")
        readme_pairs = [p.to_dict() for p in find_similar_readmes(readmes, threshold=readme_similarity_threshold)]

    created = {k: v.get("created_at") or "" for k, v in github_data.items()}
    cfg = RunConfig(
        defang=defang,
        anonymize=anonymize,
        watchdog=watchdog or [],
        exclude_domains=exclude_domains or sorted(DEFAULT_EXCLUDE_DOMAINS),
        exclude_watchdog_edges=exclude_watchdog_edges,
        output_dir=str(output_dir),
    )
    exclude = set(cfg.exclude_domains)
    node_rows, edge_rows, anon_key = _build_graph(
        cfg,
        telegram_data=telegram_data,
        github_data=github_data,
        readme_pairs=readme_pairs,
        created=created,
        exclude=exclude,
    )
    _write_graph_outputs(output_dir, node_rows, edge_rows, anon_key, anonymize)
    return {"nodes": len(node_rows), "edges": len(edge_rows)}
