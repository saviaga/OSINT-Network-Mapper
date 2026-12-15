import csv
from pathlib import Path

from onm.pipeline import RunConfig, run_pipeline

FIXTURES = Path(__file__).parent / "fixtures"


def test_dry_run_fixtures_produces_graph(tmp_path: Path):
    out = tmp_path / "out"
    cfg = RunConfig(
        output_dir=str(out),
        dry_run_fixtures=str(FIXTURES),
        watchdog=["watchdog_channel"],
        defang=True,
        anonymize=True,
        exclude_watchdog_edges=True,
    )
    counts = run_pipeline(cfg)
    assert counts["nodes"] > 0
    assert counts["edges"] > 0
    assert (out / "nodes.csv").exists()
    assert (out / "edges.csv").exists()
    assert (out / "graph.gexf").exists()
    assert (out / "manifest.csv").exists()
    assert (out / "run_log.json").exists()
    assert (out / "PRIVATE_anonymization_key.csv").exists()

    with (out / "nodes.csv").open(newline="", encoding="utf-8") as fh:
        nodes = list(csv.DictReader(fh))
    with (out / "edges.csv").open(newline="", encoding="utf-8") as fh:
        edges = list(csv.DictReader(fh))

    assert {"Id", "Label", "type"} <= set(nodes[0])
    assert {"Source", "Target", "Type", "edge_type", "Weight"} <= set(edges[0])
    assert any(n["type"] == "telegram_channel" for n in nodes)
    assert any(e["edge_type"] == "readme_copy" for e in edges)
    # Anonymized personal handle / GitHub user labels
    labels = {n["Label"] for n in nodes}
    assert any(lbl.startswith("Telegram account ") for lbl in labels)
    assert any(lbl.startswith("GitHub user ") for lbl in labels)
