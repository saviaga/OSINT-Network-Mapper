from onm.graph.build import GraphBuilder, write_gexf, write_nodes_csv, write_edges_csv
from pathlib import Path


def test_graph_edge_types_and_watchdog(tmp_path: Path):
    builder = GraphBuilder(
        exclude_domains={"youtube.com"},
        watchdog_channels={"watchdog_channel"},
        exclude_watchdog_edges=True,
        defang=True,
    )
    builder.ingest_telegram_channel(
        {
            "handle": "fixture_channel",
            "meta": {"title": "Fixture", "desc_links": [], "desc_mentions": []},
            "posts": {
                "101": {
                    "posted_at": "2026-03-01T12:00:00+00:00",
                    "post_url": "https://t.me/fixture_channel/101",
                    "forwarded_from": "source_channel",
                    "mentions": ["allied_news", "alice_osint"],
                    "bots": ["ArchiveHelperBot"],
                    "domains": ["example.com", "youtube.com"],
                    "hrefs": [],
                }
            },
        }
    )
    builder.ingest_telegram_channel(
        {
            "handle": "watchdog_channel",
            "meta": {"title": "Watchdog", "desc_links": [], "desc_mentions": []},
            "posts": {
                "10": {
                    "posted_at": "2026-03-04T10:00:00+00:00",
                    "post_url": "https://t.me/watchdog_channel/10",
                    "forwarded_from": None,
                    "mentions": ["unrelated_seller"],
                    "bots": [],
                    "domains": ["scam.example.net"],
                    "hrefs": [],
                }
            },
        }
    )
    builder.ingest_github_repo(
        {
            "full_name": "example-org/sample-tool",
            "owner_type": "Organization",
            "stars": 42,
            "telegram_links": ["fixture_channel"],
            "bot_links": ["SampleSupportBot"],
            "domains": ["docs.example.com"],
        }
    )
    builder.ingest_readme_pairs(
        [{"repo_a": "example-org/sample-tool", "repo_b": "alice-dev/sample-tool-fork", "score": 0.95}],
        repo_created={
            "example-org/sample-tool": "2024-01-10T00:00:00Z",
            "alice-dev/sample-tool-fork": "2025-06-01T00:00:00Z",
        },
    )

    nodes, edges = builder.finalize()
    edge_types = {e["edge_type"] for e in edges}
    assert "forwarded_from" in edge_types
    assert "mentions" in edge_types
    assert "links_bot" in edge_types
    assert "links_domain" in edge_types
    assert "readme_links" in edge_types
    assert "readme_copy" in edge_types

    # Watchdog citation edges excluded
    assert not any(
        e["Source"] == "watchdog_channel" and e["Target"] == "unrelated_seller" for e in edges
    )

    # Defanged domain label
    dom = next(n for n in nodes if n["Id"] == "domain:example.com")
    assert "[.]" in dom["Label"]

    # OpenCapture-compatible columns
    assert set(nodes[0]) >= {"Id", "Label", "type", "posts", "out_links", "group"}
    assert set(edges[0]) >= {"Source", "Target", "Type", "edge_type", "Weight", "evidence"}
    assert all(e["Type"] == "Directed" for e in edges)

    write_nodes_csv(tmp_path / "nodes.csv", nodes)
    write_edges_csv(tmp_path / "edges.csv", edges)
    write_gexf(tmp_path / "graph.gexf", nodes, edges)
    gexf = (tmp_path / "graph.gexf").read_text(encoding="utf-8")
    assert 'title="out_links"' in gexf
    assert 'title="group"' in gexf
