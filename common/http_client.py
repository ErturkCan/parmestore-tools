"""Polite HTTP client shared by the tracker and the gap finder.

- Opt-in: nothing is fetched unless PARMESTORE_ALLOW_NETWORK=1, which the CLIs
  only set when run with --live. It always refuses when the CI variable is set.
- Identifies itself with a clear User-Agent instead of imitating a browser.
- Waits at least `min_interval` seconds (plus jitter) between requests to the same host.
- Uses connect/read timeouts and retries connection errors, 429 and 5xx responses
  with exponential backoff, honouring Retry-After.
- Reads robots.txt once per host and refuses disallowed URLs.
"""

import logging
import os
import random
import time
from email.utils import parsedate_to_datetime
from urllib import robotparser
from urllib.parse import urlsplit

import requests

log = logging.getLogger(__name__)

AGENT_TOKEN = "parmestore-tools"
USER_AGENT = f"{AGENT_TOKEN}/0.2 (personal research; +https://github.com/ErturkCan/parmestore-tools)"
ALLOW_ENV = "PARMESTORE_ALLOW_NETWORK"
RETRY_STATUSES = {429, 500, 502, 503, 504}


class NetworkDisabled(RuntimeError):
    """Live requests were not explicitly enabled, or this is a CI run."""


class RobotsDisallowed(requests.RequestException):
    """robots.txt does not allow this URL for our user agent."""


def network_allowed(env=None) -> bool:
    env = os.environ if env is None else env
    if env.get("CI"):
        return False
    return env.get(ALLOW_ENV) == "1"


def enable_network() -> None:
    """Called by the CLIs when the user passes --live."""
    os.environ[ALLOW_ENV] = "1"


def confirm_live(live: bool, env=None) -> str | None:
    """Enable live requests for a CLI run. Returns a reason to refuse, or None."""
    env = os.environ if env is None else env
    if env.get("CI"):
        return "Refusing to send live requests because CI is set."
    if not live:
        return ("This command sends live requests to marketplace websites. "
                "Re-run it with --live to confirm; marketplaces' terms of use apply.")
    enable_network()
    return None


def _retry_after_seconds(resp) -> float | None:
    value = resp.headers.get("Retry-After")
    if not value:
        return None
    try:
        return max(float(value), 0.0)
    except ValueError:
        pass
    try:
        return max(parsedate_to_datetime(value).timestamp() - time.time(), 0.0)
    except (TypeError, ValueError):
        return None


class PoliteClient:
    def __init__(self, min_interval: float = 5.0, jitter: float = 2.0, timeout=(5, 20), retries: int = 3,
                 backoff: float = 2.0, max_backoff: float = 120.0, session=None, sleep=time.sleep,
                 clock=time.monotonic, rng=None):
        self.min_interval = min_interval
        self.jitter = jitter
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff
        self.max_backoff = max_backoff
        self.session = session or requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.sleep = sleep
        self.clock = clock
        self.rng = rng or random.Random()
        self._last_request: dict[str, float] = {}
        self._robots: dict[str, robotparser.RobotFileParser] = {}

    def _wait_turn(self, host: str) -> None:
        last = self._last_request.get(host)
        if last is not None:
            wait = self.min_interval + self.rng.uniform(0, self.jitter) - (self.clock() - last)
            if wait > 0:
                self.sleep(wait)
        self._last_request[host] = self.clock()

    def _send(self, url: str):
        """GET with rate limiting and retries. Returns the last response."""
        host = urlsplit(url).netloc
        for attempt in range(self.retries + 1):
            self._wait_turn(host)
            delay = min(self.backoff * 2 ** attempt, self.max_backoff)
            try:
                resp = self.session.get(url, timeout=self.timeout)
            except (requests.ConnectionError, requests.Timeout) as exc:
                if attempt == self.retries:
                    raise
                log.warning("%s: %s, retrying in %.0fs", url, exc.__class__.__name__, delay)
            else:
                if resp.status_code not in RETRY_STATUSES or attempt == self.retries:
                    return resp
                retry_after = _retry_after_seconds(resp)
                if retry_after is not None:
                    delay = min(max(delay, retry_after), self.max_backoff)
                log.warning("%s: HTTP %d, retrying in %.0fs", url, resp.status_code, delay)
            self.sleep(delay)
        raise AssertionError("unreachable")

    def _robots_for(self, url: str) -> robotparser.RobotFileParser:
        parts = urlsplit(url)
        base = f"{parts.scheme}://{parts.netloc}"
        if base not in self._robots:
            parser = robotparser.RobotFileParser(base + "/robots.txt")
            try:
                resp = self._send(base + "/robots.txt")
            except requests.RequestException as exc:
                log.warning("could not read %s/robots.txt (%s); not fetching from this host", base, exc)
                parser.disallow_all = True
            else:
                if resp.status_code >= 500:
                    parser.disallow_all = True  # server error: assume everything is disallowed
                elif resp.status_code >= 400:
                    parser.allow_all = True  # no robots.txt
                else:
                    parser.parse(resp.text.splitlines())
            self._robots[base] = parser
        return self._robots[base]

    def get(self, url: str):
        if not network_allowed():
            raise NetworkDisabled(
                f"live requests are disabled; run the command with --live to allow them (set {ALLOW_ENV}=1 "
                "when calling the functions directly). They never run when CI is set."
            )
        if not self._robots_for(url).can_fetch(AGENT_TOKEN, url):
            raise RobotsDisallowed(f"robots.txt disallows {url}")
        resp = self._send(url)
        resp.raise_for_status()
        return resp


_default: PoliteClient | None = None


def polite_get(url: str):
    """GET through one shared client, so the per-host rate limit applies across modules."""
    global _default
    if _default is None:
        _default = PoliteClient()
    return _default.get(url)
