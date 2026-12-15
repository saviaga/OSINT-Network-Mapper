"""Polite, logged-out HTTP GET client with retries, delay/jitter, and robots awareness."""

from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass, field
from typing import Callable, Optional
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import requests

from onm.defaults import (
    DEFAULT_DELAY_MAX,
    DEFAULT_DELAY_MIN,
    DEFAULT_MAX_RETRIES,
    USER_AGENT,
)

log = logging.getLogger(__name__)


@dataclass
class FetchResult:
    url: str
    status: int
    content: bytes
    final_url: str
    error: str = ""


@dataclass
class HttpClient:
    delay_min: float = DEFAULT_DELAY_MIN
    delay_max: float = DEFAULT_DELAY_MAX
    max_retries: int = DEFAULT_MAX_RETRIES
    user_agent: str = USER_AGENT
    respect_robots: bool = True
    timeout: float = 30.0
    session: requests.Session = field(default_factory=requests.Session)
    _robots: dict[str, Optional[RobotFileParser]] = field(default_factory=dict)
    _sleep: Callable[[float], None] = field(default=time.sleep, repr=False)

    def __post_init__(self) -> None:
        self.session.headers.update(
            {
                "User-Agent": self.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.8",
            }
        )

    def _polite_delay(self) -> None:
        lo = min(self.delay_min, self.delay_max)
        hi = max(self.delay_min, self.delay_max)
        self._sleep(random.uniform(lo, hi))

    def _robots_allowed(self, url: str) -> bool:
        if not self.respect_robots:
            return True
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin not in self._robots:
            rp = RobotFileParser()
            robots_url = origin + "/robots.txt"
            try:
                # Fetch robots without writing to evidence (lightweight check).
                resp = self.session.get(robots_url, timeout=self.timeout)
                if resp.status_code >= 400:
                    self._robots[origin] = None
                else:
                    rp.parse(resp.text.splitlines())
                    self._robots[origin] = rp
            except requests.RequestException:
                self._robots[origin] = None
            self._polite_delay()
        rp = self._robots.get(origin)
        if rp is None:
            return True
        try:
            return bool(rp.can_fetch(self.user_agent, url))
        except Exception:  # noqa: BLE001 — robots parsers can be quirky
            return True

    def get(
        self,
        url: str,
        *,
        headers: Optional[dict[str, str]] = None,
        skip_robots: bool = False,
    ) -> FetchResult:
        if not skip_robots and not self._robots_allowed(url):
            log.warning("robots.txt disallows %s — skipping", url)
            return FetchResult(url=url, status=0, content=b"", final_url=url, error="robots_disallowed")

        last_err = ""
        for attempt in range(self.max_retries + 1):
            try:
                resp = self.session.get(
                    url,
                    timeout=self.timeout,
                    headers=headers or None,
                    allow_redirects=True,
                )
                self._polite_delay()
                # Retry on 429 / 5xx
                if resp.status_code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                    backoff = (2**attempt) + random.uniform(0, 0.5)
                    log.info("HTTP %s for %s; backoff %.1fs", resp.status_code, url, backoff)
                    self._sleep(backoff)
                    continue
                return FetchResult(
                    url=url,
                    status=resp.status_code,
                    content=resp.content,
                    final_url=str(resp.url),
                )
            except requests.RequestException as exc:
                last_err = str(exc)
                if attempt < self.max_retries:
                    backoff = (2**attempt) + random.uniform(0, 0.5)
                    log.info("request error for %s: %s; backoff %.1fs", url, exc, backoff)
                    self._sleep(backoff)
                    continue
        return FetchResult(url=url, status=0, content=b"", final_url=url, error=last_err or "request_failed")
