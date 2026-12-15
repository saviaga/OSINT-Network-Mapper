"""Command-line interface for osint-network-mapper."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from onm import __version__
from onm.defaults import (
    DEFAULT_EXCLUDE_DOMAINS,
    DEFAULT_GITHUB_SEARCH_LIMIT,
    DEFAULT_POST_LIMIT,
    DEFAULT_README_SIMILARITY_THRESHOLD,
)
from onm.pipeline import (
    RunConfig,
    build_graph_from_output_dir,
    load_config_json,
    run_pipeline,
    _read_list_file,
)


def _configure_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


def _add_common_graph_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--defang", action="store_true", help="Defang domains in labels (example[.]com)")
    p.add_argument(
        "--anonymize",
        action="store_true",
        help="Replace personal accounts with aliases; write PRIVATE_anonymization_key.csv",
    )
    p.add_argument(
        "--watchdog",
        action="append",
        default=[],
        metavar="CHANNEL",
        help="Watchdog/report channel whose citation edges are excluded (repeatable)",
    )
    p.add_argument(
        "--exclude-domains",
        default="",
        help="Comma-separated extra domains to exclude from the analytical graph",
    )
    p.add_argument(
        "--keep-watchdog-edges",
        action="store_true",
        help="Keep edges originating from --watchdog channels (default: exclude them)",
    )


def _parse_exclude(extra: str) -> list[str]:
    domains = set(DEFAULT_EXCLUDE_DOMAINS)
    if extra.strip():
        for part in extra.split(","):
            part = part.strip().lower()
            if part:
                domains.add(part)
    return sorted(domains)


def _seeds_from_args(args: argparse.Namespace) -> tuple[list[str], list[str]]:
    tg: list[str] = []
    gh: list[str] = []
    if getattr(args, "telegram_seed", None):
        tg.extend(args.telegram_seed)
    if getattr(args, "telegram_seeds_file", None):
        tg.extend(_read_list_file(Path(args.telegram_seeds_file)))
    if getattr(args, "github_seed", None):
        gh.extend(args.github_seed)
    if getattr(args, "github_seeds_file", None):
        gh.extend(_read_list_file(Path(args.github_seeds_file)))
    return tg, gh


def cmd_run(args: argparse.Namespace) -> int:
    tg, gh = _seeds_from_args(args)
    cfg_dict: dict = {}
    if args.config:
        cfg_dict = load_config_json(Path(args.config))
        tg = tg or list(cfg_dict.get("telegram_seeds") or [])
        gh = gh or list(cfg_dict.get("github_seeds") or [])

    if not args.term and not tg and not gh and not args.fixtures:
        print(
            "error: provide --term and/or Telegram/GitHub seeds (or --fixtures for offline dry-run)",
            file=sys.stderr,
        )
        return 2

    watchdog = list(args.watchdog) + list(cfg_dict.get("watchdog") or [])
    exclude = _parse_exclude(args.exclude_domains)
    for d in cfg_dict.get("exclude_domains") or []:
        if d not in exclude:
            exclude.append(d)

    cfg = RunConfig(
        term=args.term or cfg_dict.get("term") or "",
        telegram_seeds=tg,
        github_seeds=gh,
        output_dir=args.output_dir or cfg_dict.get("output_dir") or "output",
        post_limit=args.post_limit,
        hops=args.hops,
        github_search_limit=args.github_limit,
        delay_min=args.delay_min,
        delay_max=args.delay_max,
        max_retries=args.max_retries,
        respect_robots=not args.ignore_robots,
        exclude_domains=exclude,
        watchdog=watchdog,
        defang=args.defang or bool(cfg_dict.get("defang")),
        anonymize=args.anonymize or bool(cfg_dict.get("anonymize")),
        exclude_watchdog_edges=not args.keep_watchdog_edges,
        readme_similarity_threshold=args.similarity_threshold,
        walk_history=not args.skip_history,
        skip_github_search=args.skip_github_search,
        dry_run_fixtures=args.fixtures,
    )
    counts = run_pipeline(cfg)
    print(f"Done. nodes={counts.get('nodes')} edges={counts.get('edges')} → {cfg.output_dir}/")
    if cfg.anonymize:
        print(
            "WARNING: PRIVATE_anonymization_key.csv must not be published.",
            file=sys.stderr,
        )
    return 0


def cmd_collect(args: argparse.Namespace) -> int:
    # collect is run without forcing graph options beyond defaults; still writes graph
    return cmd_run(args)


def cmd_build_graph(args: argparse.Namespace) -> int:
    counts = build_graph_from_output_dir(
        Path(args.input_dir),
        output_dir=Path(args.output_dir or args.input_dir),
        defang=args.defang,
        anonymize=args.anonymize,
        watchdog=args.watchdog,
        exclude_domains=_parse_exclude(args.exclude_domains),
        exclude_watchdog_edges=not args.keep_watchdog_edges,
        readme_similarity_threshold=args.similarity_threshold,
    )
    print(f"Graph rebuilt. nodes={counts['nodes']} edges={counts['edges']}")
    if args.anonymize:
        print(
            "WARNING: PRIVATE_anonymization_key.csv must not be published.",
            file=sys.stderr,
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="onm",
        description=(
            "OSINT Network Mapper — passively map Telegram channels and GitHub repos "
            "into a Gephi-ready network (public pages only, logged-out HTTP GET)."
        ),
    )
    parser.add_argument("--version", action="version", version=f"onm {__version__}")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_run_like(name: str, help_text: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--term", default="", help="Search term for GitHub repo discovery")
        p.add_argument(
            "--telegram-seed",
            action="append",
            default=[],
            metavar="CHANNEL",
            help="Seed Telegram channel handle (repeatable)",
        )
        p.add_argument("--telegram-seeds-file", help="File with one Telegram handle per line")
        p.add_argument(
            "--github-seed",
            action="append",
            default=[],
            metavar="OWNER/REPO",
            help="Seed GitHub repository (repeatable)",
        )
        p.add_argument("--github-seeds-file", help="File with one owner/repo per line")
        p.add_argument("-o", "--output-dir", default="output", help="Output directory")
        p.add_argument("--config", help="JSON config file (seeds, term, options)")
        p.add_argument("--post-limit", type=int, default=DEFAULT_POST_LIMIT)
        p.add_argument("--hops", type=int, default=0, help="Snowball hops via forwards/mentions")
        p.add_argument("--github-limit", type=int, default=DEFAULT_GITHUB_SEARCH_LIMIT)
        p.add_argument("--delay-min", type=float, default=0.8)
        p.add_argument("--delay-max", type=float, default=1.6)
        p.add_argument("--max-retries", type=int, default=3)
        p.add_argument("--ignore-robots", action="store_true")
        p.add_argument("--skip-history", action="store_true", help="Do not walk history for first-post date")
        p.add_argument("--skip-github-search", action="store_true")
        p.add_argument(
            "--similarity-threshold",
            type=float,
            default=DEFAULT_README_SIMILARITY_THRESHOLD,
        )
        p.add_argument(
            "--fixtures",
            help="Offline dry-run: path to fixture directory (no network)",
        )
        _add_common_graph_args(p)
        p.set_defaults(func=cmd_run if name == "run" else cmd_collect)
        return p

    add_run_like("run", "Discover, collect, extract, and build the graph")
    add_run_like("collect", "Same as run (collect + graph); kept for scripting clarity")

    bg = sub.add_parser("build-graph", help="Rebuild nodes/edges/gexf from a prior collect output dir")
    bg.add_argument("-i", "--input-dir", required=True, help="Directory with telegram.json / github.json")
    bg.add_argument("-o", "--output-dir", default="", help="Defaults to --input-dir")
    bg.add_argument(
        "--similarity-threshold",
        type=float,
        default=DEFAULT_README_SIMILARITY_THRESHOLD,
    )
    _add_common_graph_args(bg)
    bg.set_defaults(func=cmd_build_graph)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _configure_logging(args.verbose)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
