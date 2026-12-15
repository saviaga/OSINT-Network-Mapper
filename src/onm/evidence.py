"""Evidence store: raw responses on disk + SHA-256 manifest CSV + run log."""

from __future__ import annotations

import csv
import hashlib
import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from onm import __version__
from onm.defaults import MANIFEST_COLUMNS


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class EvidenceStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.raw_dir = self.root / "raw"
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.root / "manifest.csv"
        self._rows: list[dict[str, str]] = []
        if self.manifest_path.exists():
            with self.manifest_path.open(newline="", encoding="utf-8") as fh:
                self._rows = list(csv.DictReader(fh))

    def save(
        self,
        *,
        url: str,
        content: bytes,
        status: int | str,
        relative_path: str,
        fetched_at: Optional[str] = None,
    ) -> dict[str, str]:
        path = self.raw_dir / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        digest = sha256_bytes(content)
        row = {
            "url": url,
            "fetched_at_utc": fetched_at or utc_now_iso(),
            "sha256": digest,
            "status": str(status),
            "path": str(path.relative_to(self.root)).replace("\\", "/"),
        }
        self._rows.append(row)
        self._flush_manifest()
        return row

    def _flush_manifest(self) -> None:
        with self.manifest_path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(MANIFEST_COLUMNS))
            writer.writeheader()
            writer.writerows(self._rows)

    @property
    def count(self) -> int:
        return len(self._rows)


def package_versions() -> dict[str, str]:
    versions: dict[str, str] = {}
    for name in ("requests", "bs4", "networkx"):
        try:
            mod = __import__(name if name != "bs4" else "bs4")
            versions[name if name != "bs4" else "beautifulsoup4"] = getattr(
                mod, "__version__", "unknown"
            )
        except Exception:  # noqa: BLE001
            versions[name] = "unavailable"
    # beautifulsoup4 exposes version via bs4.__version__ sometimes missing — try importlib
    try:
        from importlib.metadata import version

        versions["beautifulsoup4"] = version("beautifulsoup4")
        versions["requests"] = version("requests")
        versions["networkx"] = version("networkx")
    except Exception:  # noqa: BLE001
        pass
    return versions


def write_run_log(
    path: Path,
    *,
    args: dict[str, Any],
    counts: dict[str, Any],
    started_at: str,
    finished_at: Optional[str] = None,
) -> None:
    payload = {
        "tool_name": "osint-network-mapper",
        "tool_version": __version__,
        "started_at_utc": started_at,
        "finished_at_utc": finished_at or utc_now_iso(),
        "python": {
            "version": sys.version.split()[0],
            "implementation": platform.python_implementation(),
            "platform": platform.platform(),
        },
        "packages": package_versions(),
        "args": args,
        "counts": counts,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
