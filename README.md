# osint-network-mapper

Passive, logged-out collector that maps how **public Telegram channels**, **GitHub repos**, **websites**, and **bots** connect around a topic — and writes a **Gephi Lite–ready network** with evidence on disk.

*(Originally built for a brand-attribution study; the tool is general-purpose for any topic.)*

Graph exports are compatible with the companion Chrome extension [saviaga/OpenCapture-OSINT](https://github.com/saviaga/OpenCapture-OSINT) **Export graph** feature (same column names and Telegram edge types), so outputs can be merged.

## Purpose

**Problem.** Public activity around a topic, campaign, or product often spans Telegram channels that forward and mention each other, bots that onboard users, websites that sell or amplify, and GitHub repos whose READMEs copy one another or link back to Telegram. Those links are visible on public pages, but stitching them into an evidence-backed map by hand is slow and hard to reproduce.

**Who it is for.** OSINT researchers, trust & safety and threat-intel analysts, journalists, and students who need a defensible, logged-out map of public infrastructure — not a scraper that joins, posts, or downloads malware.

**What questions it helps answer.**

- Who amplifies a topic most (high out-degree channels/repos)?
- Which accounts share infrastructure (common domains, bots, or copied READMEs)?
- Which clusters are separate vs. falsely joined by a watchdog/report channel that only *cites* others?

Typical subjects include scam or impostor brands, influence or coordination campaigns, product ecosystems, extremist or fraud networks, and misinformation clusters — always using **public** sources you are authorized to study.

## Ethics and ground rules

- **Public information only.** Logged-out pages: `https://t.me/s/<channel>`, GitHub API metadata and READMEs.
- **No interaction.** Never logs in, joins, follows, posts, stars, or forks.
- **No private individuals as research subjects.** Prefer channels, orgs, and infrastructure. Use `--anonymize` when personal accounts appear; keep `PRIVATE_anonymization_key.csv` offline and never publish it.
- **Do not mirror malicious code.** README text and repo metadata only — no clone, no source download, no execution.
- **Store raw data privately.** Treat `output/` as sensitive work product.
- You are responsible for site terms, applicable law, and institutional ethics review.

## How to use it

### Install

Python **3.10+**.

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
# or: pip install -r requirements.txt && pip install -e .
```

Optional: set `GITHUB_TOKEN` (or `GH_TOKEN`) to raise GitHub API rate limits. Never required; never logged or printed.

### Step 1 — Choose a term and/or seeds

Pick a **search term** (for GitHub discovery) and/or lists of **seed Telegram channels** and **GitHub repos** you are allowed to study. Seeds are public handles (`t.me/s/<channel>`) and `owner/repo` names.

### Step 2 — Run

```bash
onm run \
  --term "YOUR TOPIC" \
  --telegram-seed some_public_channel \
  --github-seed "owner/repo" \
  --post-limit 60 \
  --hops 0 \
  --defang \
  -o output/my_case
```

Offline check (no network):

```bash
onm run --fixtures tests/fixtures -o output/demo --defang --anonymize --watchdog watchdog_channel
```

### Step 3 — What each output file means

| File | Meaning |
|------|---------|
| `nodes.csv` | Graph nodes (`Id`, `Label`, `type`, `posts`, `out_links`, `group`) |
| `edges.csv` | Directed edges (`Source`, `Target`, `Type=Directed`, `edge_type`, `Weight`, timestamps, `evidence`) |
| `graph.gexf` | Same graph as GEXF 1.3 for single-file import |
| `manifest.csv` | Provenance: `url`, `fetched_at_utc`, `sha256`, `status`, `path` for every raw response |
| `run_log.json` | Tool version, CLI args, Python/package versions, object counts |
| `telegram.json` / `github.json` | Structured extractions (posts, entities, README links) |
| `readme_pairs.json` | Near-duplicate README pairs with similarity scores |
| `raw/` | Saved HTML / API JSON / README bytes |
| `PRIVATE_anonymization_key.csv` | Deanonymization map (**do not publish**; only with `--anonymize`) |

### Step 4 — Import into [Gephi Lite](https://gephi.org/gephi-lite/)

1. **File → Import** → `nodes.csv` as a node list (`Id` = id, `Label` = label).
2. Import `edges.csv` as an edge list (`Source` / `Target`; directed). Or open `graph.gexf` alone.
3. Appearance: **color nodes by `group`**, **size by `out_links`**.
4. Filter or partition on `type` and `edge_type` (forwards vs mentions vs domains vs README copies).

### Step 5 — Verify edges and cite your methods

- Open an edge’s `evidence` URLs (Telegram post or README) and confirm the link or forward is visible on the public page.
- Check `manifest.csv`: `shasum -a 256 output/my_case/raw/...` should match the row’s `sha256`.
- Copy versions from `run_log.json` into your write-up (see [Citing in a write-up](#citing-in-a-write-up)).

### Example commands (neutral seeds)

**OSINT / infosec topic (GitHub search + one public channel):**

```bash
onm run \
  --term "open source intelligence" \
  --telegram-seed telegram \
  --post-limit 40 \
  --hops 0 \
  --defang \
  -o output/osint_demo
```

**Python packaging ecosystem (repos only):**

```bash
onm run \
  --term "python packaging" \
  --github-seed "pypa/sampleproject" \
  --github-limit 15 \
  --skip-history \
  --defang \
  -o output/packaging_demo
```

**Known seeds from a config file:**

```bash
onm run --config examples/config.example.json
```

### Commands and options

| Command | Role |
|---------|------|
| `onm run` | Discover → collect → extract → graph |
| `onm collect` | Alias of `run` |
| `onm build-graph -i DIR` | Rebuild graph from prior `telegram.json` / `github.json` |

- `--hops N` — snowball via Telegram forwards/mentions (and README→Telegram when hops > 0)
- `--post-limit 60` — max posts per channel (`?before=` paging on `t.me/s/…`)
- `--delay-min` / `--delay-max` — polite delay with jitter
- `--exclude-domains a.com,b.com` — extra domains to drop (YouTube, X, Google, Imgur, etc. already excluded by default)
- `--watchdog CHANNEL` — report/watchdog channel; its citation edges are **excluded** from the analytical graph (`--keep-watchdog-edges` to keep them)
- `--defang` — `example[.]com` in labels / evidence URLs
- `--anonymize` — `Telegram account A`, `GitHub user 1`, … + private key file

## Graph schema

Compatible with OpenCapture-OSINT **Export graph**, extended for GitHub.

### Nodes

| Column | Notes |
|--------|--------|
| `Id` | Lowercase Telegram handle; `domain:host`; `github:owner/repo`; `github_owner:login` |
| `Label` | Display label (defanged/anonymized when those flags are set) |
| `type` | `telegram_channel` / `telegram_bot` / `telegram_handle` / `domain` / `github_repo` / `github_user` / `github_org` |
| `posts` | Post count (channels) or stars (repos) |
| `out_links` | Out-degree |
| `group` | Community id (Louvain when available, else connected component) |

### Edges

| Column | Notes |
|--------|--------|
| `Source` / `Target` | Node `Id`s |
| `Type` | Always `Directed` |
| `edge_type` | See below |
| `Weight` | Occurrence count |
| `first_seen` / `last_seen` | When known |
| `evidence` | Sample evidence URLs (up to 5, space-separated) |

| `edge_type` | Meaning |
|-------------|---------|
| `forwarded_from` | Channel forwarded a post from target |
| `mentions` | Channel mentioned / linked another non-bot handle |
| `links_bot` | Channel linked a bot (`*bot` or `?start=`) |
| `links_domain` | Channel linked an external domain |
| `readme_links` | GitHub README/description links to Telegram/bot/domain |
| `readme_copy` | Near-duplicate README pair (score in evidence) |

## Limits

- `t.me/s/<channel>` works only for **public** channels with a web preview.
- Previews show a **recent** window; older posts need `?before=` paging up to `--post-limit`.
- Unauthenticated GitHub Search/README calls are rate-limited; use `GITHUB_TOKEN` for larger runs.
- README similarity is shingle Jaccard — useful for copy detection, not forensic plagiarism analysis.
- Repository source trees are never downloaded.

## Citing in a write-up

> Collection was performed with **osint-network-mapper** `0.1.0` (Python 3.x; dependencies pinned in `pyproject.toml` / `requirements.txt`). Only logged-out HTTP GET requests were made to public Telegram channel previews (`t.me/s/…`) and the public GitHub API (repository metadata and READMEs). No accounts were joined, followed, or messaged; repository source trees were not cloned. Each response was stored under `output/raw/` with SHA-256 digests recorded in `manifest.csv`. Tool arguments, versions, and object counts are recorded in `run_log.json`. Graph tables (`nodes.csv`, `edges.csv`, `graph.gexf`) use the OpenCapture-OSINT export schema (extended with `readme_links` / `readme_copy`).

## Development

```bash
pip install -e ".[dev]"
pytest -q
onm run --fixtures tests/fixtures -o /tmp/onm-demo
```

## License

MIT — see [LICENSE](LICENSE).
