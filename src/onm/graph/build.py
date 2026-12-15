"""Build Gephi-ready nodes/edges compatible with OpenCapture-OSINT Export graph."""

from __future__ import annotations

import csv
import logging
import warnings
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

import networkx as nx

from onm.defaults import (
    DEFAULT_EXCLUDE_DOMAINS,
    EDGE_COLUMNS,
    NODE_COLUMNS,
)
from onm.extract.links import is_bot_handle
from onm.github.similarity import ReadmePair

log = logging.getLogger(__name__)


def defang_domain(host: str) -> str:
    return str(host or "").replace(".", "[.]")


def defang_url(url: str) -> str:
    return (
        str(url or "")
        .replace("https://", "hxxps://")
        .replace("http://", "hxxp://")
        .replace(".", "[.]")
    )


@dataclass
class GraphBuilder:
    exclude_domains: set[str] = field(default_factory=lambda: set(DEFAULT_EXCLUDE_DOMAINS))
    watchdog_channels: set[str] = field(default_factory=set)
    defang: bool = False
    anonymize: bool = False
    exclude_watchdog_edges: bool = True

    nodes: dict[str, dict[str, Any]] = field(default_factory=OrderedDict)
    edges: dict[tuple[str, str, str], dict[str, Any]] = field(default_factory=OrderedDict)
    excluded_platform: list[tuple[str, str, int]] = field(default_factory=list)
    anon_key: list[dict[str, str]] = field(default_factory=list)
    _tg_anon: dict[str, str] = field(default_factory=dict)
    _gh_anon: dict[str, str] = field(default_factory=dict)
    _tg_anon_i: int = 0
    _gh_anon_i: int = 0

    def _ensure_node(self, nid: str, *, label: str, ntype: str, posts: int = 0) -> dict[str, Any]:
        n = self.nodes.get(nid)
        if n is None:
            n = {"Id": nid, "Label": label, "type": ntype, "posts": posts}
            self.nodes[nid] = n
        else:
            if ntype == "telegram_channel" and n["type"] == "telegram_handle":
                n["type"] = "telegram_channel"
            if ntype == "telegram_bot" and n["type"] != "telegram_bot":
                n["type"] = "telegram_bot"
            if ntype == "github_repo" and n["type"] != "github_repo":
                n["type"] = "github_repo"
            if label and (not n.get("Label") or n["Label"] == nid):
                n["Label"] = label
            n["posts"] = int(n.get("posts") or 0) + posts
        return n

    def _add_edge(
        self,
        source: str,
        target: str,
        edge_type: str,
        *,
        when: str = "",
        evidence: str = "",
        weight: int = 1,
    ) -> None:
        if not source or not target or source == target:
            return
        key = (source, target, edge_type)
        e = self.edges.get(key)
        if e is None:
            e = {
                "Source": source,
                "Target": target,
                "Type": "Directed",
                "edge_type": edge_type,
                "Weight": 0,
                "first_seen": when or "",
                "last_seen": when or "",
                "evidence": [],
            }
            self.edges[key] = e
        e["Weight"] += weight
        if when:
            if not e["first_seen"] or when < e["first_seen"]:
                e["first_seen"] = when
            if not e["last_seen"] or when > e["last_seen"]:
                e["last_seen"] = when
        if evidence and len(e["evidence"]) < 5 and evidence not in e["evidence"]:
            e["evidence"].append(evidence)

    def tg_node_id(self, handle: str) -> str:
        return handle.lstrip("@").lower()

    def domain_node_id(self, host: str) -> str:
        return f"domain:{host.lower()}"

    def github_node_id(self, full_name: str) -> str:
        return f"github:{full_name}"

    def add_telegram_channel(
        self,
        handle: str,
        *,
        title: str = "",
        posts_count: int = 0,
        is_seed: bool = True,
    ) -> str:
        hid = self.tg_node_id(handle)
        label = f"@{handle.lstrip('@')}"
        if title:
            label = f"@{handle.lstrip('@')}"
        ntype = "telegram_channel" if is_seed else "telegram_channel"
        self._ensure_node(hid, label=label, ntype=ntype, posts=posts_count)
        return hid

    def add_telegram_target(self, handle: str, *, as_bot: bool = False) -> str:
        handle = handle.lstrip("@")
        hid = self.tg_node_id(handle)
        if as_bot or is_bot_handle(handle):
            self._ensure_node(hid, label=f"@{handle}", ntype="telegram_bot")
        else:
            self._ensure_node(hid, label=f"@{handle}", ntype="telegram_handle")
        return hid

    def add_domain(self, host: str) -> Optional[str]:
        host = host.lower().strip()
        if not host or host in self.exclude_domains:
            return None
        nid = self.domain_node_id(host)
        label = defang_domain(host) if self.defang else host
        self._ensure_node(nid, label=label, ntype="domain")
        return nid

    def add_github_repo(
        self,
        full_name: str,
        *,
        stars: int = 0,
        owner_type: str = "User",
    ) -> str:
        nid = self.github_node_id(full_name)
        self._ensure_node(nid, label=full_name, ntype="github_repo", posts=stars)
        # Track individual GitHub users as nodes for --anonymize (no edge required).
        owner = full_name.split("/", 1)[0]
        owner_id = f"github_owner:{owner.lower()}"
        otype = "github_org" if str(owner_type).lower() in ("organization", "org") else "github_user"
        self._ensure_node(owner_id, label=owner, ntype=otype)
        return nid

    def ingest_telegram_channel(self, collection: dict[str, Any]) -> None:
        handle = collection.get("handle") or collection.get("meta", {}).get("handle")
        if not handle:
            return
        meta = collection.get("meta") or {}
        posts = collection.get("posts") or {}
        src = self.add_telegram_channel(handle, title=meta.get("title") or "", posts_count=len(posts))
        is_watchdog = handle.lower() in {w.lower().lstrip("@") for w in self.watchdog_channels}

        def maybe_edge(tgt: str, etype: str, when: str, evidence: str) -> None:
            if is_watchdog and self.exclude_watchdog_edges:
                return
            self._add_edge(src, tgt, etype, when=when, evidence=evidence)

        for _pid, p in posts.items():
            if isinstance(p, dict):
                post = p
            else:
                post = p.to_dict()
            when = post.get("posted_at") or ""
            evidence = post.get("post_url") or ""
            if self.defang and evidence:
                evidence = defang_url(evidence)

            fwd = post.get("forwarded_from")
            if fwd and not str(fwd).startswith("("):
                tgt = self.add_telegram_target(str(fwd).lstrip("@"), as_bot=False)
                # Forward sources treated as channels when known from preview page
                self.nodes[tgt]["type"] = "telegram_channel"
                maybe_edge(tgt, "forwarded_from", when, evidence)

            for m in post.get("mentions") or []:
                tgt = self.add_telegram_target(m, as_bot=False)
                maybe_edge(tgt, "mentions", when, evidence)

            for b in post.get("bots") or []:
                tgt = self.add_telegram_target(b, as_bot=True)
                maybe_edge(tgt, "links_bot", when, evidence)

            for d in post.get("domains") or []:
                if d.lower() in self.exclude_domains:
                    self.excluded_platform.append((src, d, 1))
                    continue
                tgt = self.add_domain(d)
                if tgt:
                    maybe_edge(tgt, "links_domain", when, evidence)

        # Description links
        for href in meta.get("desc_links") or []:
            from onm.extract.links import classify_href

            c = classify_href(href, exclude_domains=self.exclude_domains)
            if not c:
                continue
            evidence = f"https://t.me/s/{handle}"
            if self.defang:
                evidence = defang_url(evidence)
            if c.kind == "tg":
                tgt = self.add_telegram_target(c.value)
                maybe_edge(tgt, "mentions", "", evidence)
            elif c.kind == "bot":
                tgt = self.add_telegram_target(c.value, as_bot=True)
                maybe_edge(tgt, "links_bot", "", evidence)
            elif c.kind == "domain":
                tgt = self.add_domain(c.value)
                if tgt:
                    maybe_edge(tgt, "links_domain", "", evidence)
            elif c.kind == "platform":
                self.excluded_platform.append((src, c.value, 1))

    def ingest_github_repo(self, repo: dict[str, Any]) -> None:
        full_name = repo.get("full_name")
        if not full_name:
            return
        src = self.add_github_repo(
            full_name,
            stars=int(repo.get("stars") or 0),
            owner_type=repo.get("owner_type") or "User",
        )
        evidence = f"https://github.com/{full_name}#readme"
        if self.defang:
            evidence = defang_url(evidence)

        for t in repo.get("telegram_links") or []:
            tgt = self.add_telegram_target(t)
            self._add_edge(src, tgt, "readme_links", evidence=evidence)

        for b in repo.get("bot_links") or []:
            tgt = self.add_telegram_target(b, as_bot=True)
            self._add_edge(src, tgt, "readme_links", evidence=evidence)

        for d in repo.get("domains") or []:
            if d.lower() in self.exclude_domains:
                self.excluded_platform.append((src, d, 1))
                continue
            tgt = self.add_domain(d)
            if tgt:
                self._add_edge(src, tgt, "readme_links", evidence=evidence)

    def ingest_readme_pairs(
        self,
        pairs: Iterable[ReadmePair | dict[str, Any]],
        *,
        repo_created: Optional[dict[str, str]] = None,
    ) -> None:
        repo_created = repo_created or {}
        for pair in pairs:
            if isinstance(pair, ReadmePair):
                a, b, score = pair.repo_a, pair.repo_b, pair.score
            else:
                a, b, score = pair["repo_a"], pair["repo_b"], float(pair.get("score") or 0)
            # Direction: newer copy -> older original when dates known
            ca = repo_created.get(a, "")
            cb = repo_created.get(b, "")
            src, tgt = a, b
            if ca and cb and ca > cb:
                src, tgt = a, b  # a newer -> b older
            elif ca and cb and cb > ca:
                src, tgt = b, a
            sid = self.github_node_id(src)
            tid = self.github_node_id(tgt)
            if sid not in self.nodes:
                self.add_github_repo(src)
            if tid not in self.nodes:
                self.add_github_repo(tgt)
            self._add_edge(
                sid,
                tid,
                "readme_copy",
                evidence=f"README text similarity {score}",
                weight=1,
            )

    def _anonymize_labels(self) -> None:
        if not self.anonymize:
            return
        for n in self.nodes.values():
            ntype = n["type"]
            nid = n["Id"]
            if ntype == "telegram_handle":
                if nid not in self._tg_anon:
                    self._tg_anon_i += 1
                    letter = (
                        chr(64 + self._tg_anon_i)
                        if self._tg_anon_i <= 26
                        else str(self._tg_anon_i)
                    )
                    alias = f"Telegram account {letter}"
                    self._tg_anon[nid] = alias
                    self.anon_key.append(
                        {
                            "alias": alias,
                            "original_id": nid,
                            "original_label": n["Label"],
                            "type": ntype,
                        }
                    )
                n["Label"] = self._tg_anon[nid]
            elif ntype == "github_user":
                if nid not in self._gh_anon:
                    self._gh_anon_i += 1
                    alias = f"GitHub user {self._gh_anon_i}"
                    self._gh_anon[nid] = alias
                    self.anon_key.append(
                        {
                            "alias": alias,
                            "original_id": nid,
                            "original_label": n["Label"],
                            "type": ntype,
                        }
                    )
                n["Label"] = self._gh_anon[nid]

    def finalize(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        # Drop unused isolates that never got edges (keep seeds / repos; keep users when anonymizing)
        used = {e["Source"] for e in self.edges.values()} | {e["Target"] for e in self.edges.values()}
        keep_types = {"telegram_channel", "github_repo"}
        if self.anonymize:
            keep_types |= {"github_user"}
        self.nodes = OrderedDict(
            (k, v)
            for k, v in self.nodes.items()
            if k in used or v["type"] in keep_types
        )

        G = nx.DiGraph()
        for n in self.nodes.values():
            G.add_node(n["Id"])
        for e in self.edges.values():
            if e["Source"] in G and e["Target"] in G:
                G.add_edge(e["Source"], e["Target"])

        out_deg = dict(G.out_degree())
        groups = _community_groups(G)

        self._anonymize_labels()

        node_rows = []
        for n in self.nodes.values():
            node_rows.append(
                {
                    "Id": n["Id"],
                    "Label": n["Label"],
                    "type": n["type"],
                    "posts": n.get("posts") or 0,
                    "out_links": out_deg.get(n["Id"], 0),
                    "group": groups.get(n["Id"], 0),
                }
            )
        node_rows.sort(key=lambda r: r["Id"])

        edge_rows = []
        for e in self.edges.values():
            if e["Source"] not in self.nodes or e["Target"] not in self.nodes:
                continue
            if e.get("Weight", 0) <= 0 and e["edge_type"] != "readme_copy":
                continue
            evidence = e["evidence"]
            if isinstance(evidence, list):
                evidence = " ".join(evidence)
            edge_rows.append(
                {
                    "Source": e["Source"],
                    "Target": e["Target"],
                    "Type": "Directed",
                    "edge_type": e["edge_type"],
                    "Weight": e["Weight"],
                    "first_seen": e.get("first_seen") or "",
                    "last_seen": e.get("last_seen") or "",
                    "evidence": evidence,
                }
            )
        edge_rows.sort(key=lambda r: (r["Source"], r["Target"], r["edge_type"]))
        return node_rows, edge_rows


def _community_groups(G: nx.DiGraph) -> dict[str, int]:
    if G.number_of_nodes() == 0:
        return {}
    U = G.to_undirected()
    try:
        from networkx.algorithms.community import louvain_communities

        communities = louvain_communities(U, seed=42)
        mapping: dict[str, int] = {}
        for i, comm in enumerate(sorted(communities, key=lambda c: (-len(c), sorted(c)[0] if c else ""))):
            for node in comm:
                mapping[node] = i
        return mapping
    except Exception as exc:  # noqa: BLE001
        warnings.warn(f"Louvain unavailable ({exc}); using connected components as group")
        mapping = {}
        for i, comp in enumerate(sorted(nx.connected_components(U), key=lambda c: (-len(c), sorted(c)[0]))):
            for node in comp:
                mapping[node] = i
        return mapping


def write_nodes_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(NODE_COLUMNS))
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in NODE_COLUMNS})


def write_edges_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(EDGE_COLUMNS))
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in EDGE_COLUMNS})


def write_anonymization_key(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = ["alias", "original_id", "original_label", "type"]
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})


def write_gexf(
    path: Path,
    node_rows: list[dict[str, Any]],
    edge_rows: list[dict[str, Any]],
    *,
    creator: str = "osint-network-mapper",
) -> None:
    from datetime import date
    from xml.sax.saxutils import escape

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<gexf xmlns="http://gexf.net/1.3" version="1.3">',
        f'  <meta lastmodifieddate="{date.today().isoformat()}">',
        f"    <creator>{escape(creator)}</creator>",
        "    <description>OSINT Network Mapper graph export</description>",
        "  </meta>",
        '  <graph mode="static" defaultedgetype="directed">',
        '    <attributes class="node">',
        '      <attribute id="0" title="type" type="string"/>',
        '      <attribute id="1" title="out_links" type="integer"/>',
        '      <attribute id="2" title="group" type="integer"/>',
        '      <attribute id="3" title="posts" type="integer"/>',
        "    </attributes>",
        '    <attributes class="edge">',
        '      <attribute id="0" title="edge_type" type="string"/>',
        '      <attribute id="1" title="first_seen" type="string"/>',
        '      <attribute id="2" title="last_seen" type="string"/>',
        '      <attribute id="3" title="evidence" type="string"/>',
        "    </attributes>",
        "    <nodes>",
    ]
    for n in node_rows:
        lines.append(
            f'      <node id="{escape(str(n["Id"]))}" label="{escape(str(n["Label"]))}">'
            f"<attvalues>"
            f'<attvalue for="0" value="{escape(str(n["type"]))}"/>'
            f'<attvalue for="1" value="{escape(str(n["out_links"]))}"/>'
            f'<attvalue for="2" value="{escape(str(n["group"]))}"/>'
            f'<attvalue for="3" value="{escape(str(n["posts"]))}"/>'
            f"</attvalues></node>"
        )
    lines.append("    </nodes>")
    lines.append("    <edges>")
    for i, e in enumerate(edge_rows):
        lines.append(
            f'      <edge id="{i}" source="{escape(str(e["Source"]))}" '
            f'target="{escape(str(e["Target"]))}" weight="{escape(str(e["Weight"]))}">'
            f"<attvalues>"
            f'<attvalue for="0" value="{escape(str(e["edge_type"]))}"/>'
            f'<attvalue for="1" value="{escape(str(e.get("first_seen") or ""))}"/>'
            f'<attvalue for="2" value="{escape(str(e.get("last_seen") or ""))}"/>'
            f'<attvalue for="3" value="{escape(str(e.get("evidence") or ""))}"/>'
            f"</attvalues></edge>"
        )
    lines.append("    </edges>")
    lines.append("  </graph>")
    lines.append("</gexf>")
    lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
