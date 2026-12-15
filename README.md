# osint-network-mapper

Passive, logged-out OSINT collector that maps **public Telegram channel previews** and **GitHub repository metadata/READMEs** into a **Gephi Lite–ready network** with evidence on disk.

Give it a search term and/or seed Telegram channels and GitHub repos. It discovers related entities, fetches only public pages over HTTP GET, extracts structured evidence, and writes `nodes.csv` / `edges.csv` / `graph.gexf` plus a collection manifest.

Graph exports are compatible with the companion Chrome extension [saviaga/OpenCapture-OSINT](https://github.com/saviaga/OpenCapture-OSINT) **Export graph** feature (same column names and Telegram edge types), so outputs can be merged.

## Ethics and ground rules

- **Public information only.** The tool fetches logged-out public pages (`https://t.me/s/<channel>`, GitHub API/HTML for metadata and READMEs).
- **No interaction.** It never logs in, joins channels, follows bots, posts, stars, forks, or otherwise interacts.
- **No private individuals as research subjects.** Prefer brands, channels, orgs, and infrastructure. Use `--anonymize` when personal accounts appear, and keep `PRIVATE_anonymization_key.csv` offline.
- **Do not mirror malicious code.** The tool fetches README text and repo metadata only — it does **not** clone repositories or download/execute source trees.
- **Store raw data privately.** Manifests, HTML, and README copies under `output/` are evidence for your write-up; treat them as sensitive work product.
- You are responsible for complying with site terms, applicable law, and your institutional ethics review.

## Install

Python **3.10+**.

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
# or: pip install -r requirements.txt && pip install -e .
```

Optional: set `GITHUB_TOKEN` (or `GH_TOKEN`) in the environment to raise GitHub API rate limits. The token is **never required**, **never written to logs**, and never printed.

## Quickstart (offline fixtures)

No network — useful to verify install and inspect outputs:

```bash
onm run --fixtures tests/fixtures -o output/demo --defang --anonymize --watchdog watchdog_channel
```

Expected under `output/demo/`:

| File | Purpose |
|------|---------|
| `nodes.csv` / `edges.csv` | Gephi Lite node/edge tables |
| `graph.gexf` | Single-file GEXF 1.3 graph |
| `manifest.csv` | `url, fetched_at_utc, sha256, status, path` for each raw response |
| `run_log.json` | Tool version, args, Python/package versions, counts |
| `telegram.json` / `github.json` | Extracted structured evidence |
| `readme_pairs.json` | Near-duplicate README pairs + scores |
| `raw/` | Saved HTML/JSON/README bytes |
| `PRIVATE_anonymization_key.csv` | **Do not publish** (only with `--anonymize`) |

## Quickstart (live, neutral example)

Use a neutral term and seeds you are authorized to study:

```bash
onm run \
  --term "open source intelligence" \
  --telegram-seed telegram \
  --github-seed "github/gitignore" \
  --post-limit 60 \
  --hops 0 \
  --defang \
  -o output/osint_demo
```

Or via config:

```bash
onm run --config examples/config.example.json
```

### Commands

| Command | Role |
|---------|------|
| `onm run` | Discover → collect → extract → graph |
| `onm collect` | Alias of `run` (same pipeline) |
| `onm build-graph -i output/osint_demo` | Rebuild graph from prior `telegram.json` / `github.json` |

### Useful options

- `--hops N` — snowball N hops following Telegram forwards/mentions (and README→Telegram links when hops > 0)
- `--post-limit 60` — max posts per channel (scrolls `?before=` on `t.me/s/…`)
- `--delay-min` / `--delay-max` — polite delay with jitter between requests
- `--exclude-domains a.com,b.com` — extra domains dropped from the analytical graph (a default platform list already excludes YouTube, X, Google, Imgur, etc.)
- `--watchdog CHANNEL` — mark report/watchdog channels; their citation edges are **excluded** from the analytical graph (use `--keep-watchdog-edges` to retain them)
- `--defang` — `example[.]com` in domain labels (and defanged evidence URLs)
- `--anonymize` — replace individual Telegram handles and GitHub users with `Telegram account A`, `GitHub user 1`, …; writes `PRIVATE_anonymization_key.csv`

## Outputs and graph schema

Compatible with OpenCapture-OSINT **Export graph**, extended for GitHub.

### `nodes.csv`

| Column | Notes |
|--------|--------|
| `Id` | Stable id: lowercase Telegram handle; `domain:host`; `github:owner/repo`; `github_owner:login` |
| `Label` | Display label (`@handle`, domain, repo). Defanged/anonymized when those flags are set |
| `type` | `telegram_channel` / `telegram_bot` / `telegram_handle` / `domain` / `github_repo` / `github_user` / `github_org` |
| `posts` | Post count (channels) or stars (repos) |
| `out_links` | Out-degree |
| `group` | Community id (Louvain when available, else connected component) |

### `edges.csv`

| Column | Notes |
|--------|--------|
| `Source` / `Target` | Node `Id`s |
| `Type` | Always `Directed` |
| `edge_type` | See below |
| `Weight` | Occurrence count |
| `first_seen` / `last_seen` | Timestamps when known |
| `evidence` | Sample evidence URLs (space-separated, up to 5) |

**Edge types**

| `edge_type` | Meaning |
|-------------|---------|
| `forwarded_from` | Channel forwarded a post from target |
| `mentions` | Channel mentioned / linked another non-bot handle |
| `links_bot` | Channel linked a bot (`*bot` or `?start=`) |
| `links_domain` | Channel linked an external domain |
| `readme_links` | GitHub README (or description) links to Telegram/bot/domain |
| `readme_copy` | Near-duplicate README pair (similarity score in evidence) |

### Import into [Gephi Lite](https://gephi.org/gephi-lite/)

1. **File → Import** → import `nodes.csv` as a node list (`Id` = id, `Label` = label).
2. Import `edges.csv` as an edge list (`Source` / `Target`; directed).
3. Or open `graph.gexf` as a single file.
4. Appearance: **color by `group`**, **size by `out_links`**. Filter or partition on `type` / `edge_type`.

## Limits

- `t.me/s/<channel>` only works for **public** channels with a web preview. Private groups, contacts without a preview, and join-only pages yield little or no post data.
- Preview pages expose a **recent window** of posts; older history requires paging with `?before=` up to `--post-limit` (and optional first-post walk).
- GitHub Search and README API calls are rate-limited when unauthenticated; set `GITHUB_TOKEN` for larger runs.
- README similarity is shingle Jaccard on normalized text — useful for copy detection, not plagiarism forensics.
- The tool does not download repository source code.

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
