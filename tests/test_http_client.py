"""common.http_client with a fake session: no request leaves the machine."""

import subprocess
import sys

import pytest
import requests

from common import http_client
from common.http_client import USER_AGENT, NetworkDisabled, PoliteClient, RobotsDisallowed, confirm_live

ROBOTS_OK = "User-agent: *\nDisallow: /private\n"


class FakeResponse:
    def __init__(self, status=200, text="", headers=None):
        self.status_code = status
        self.text = text
        self.headers = headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")


class FakeSession:
    """Answers robots.txt from `robots` and other URLs from a queue of results."""

    def __init__(self, results=(), robots=None):
        self.headers = {}
        self.results = list(results)
        self.robots = robots if robots is not None else FakeResponse(text=ROBOTS_OK)
        self.calls = []

    def get(self, url, timeout=None):
        self.calls.append((url, timeout))
        result = self.robots if url.endswith("/robots.txt") else self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


class FakeClock:
    def __init__(self):
        self.now = 1000.0
        self.sleeps = []

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def make_client(session, clock=None, **kwargs):
    clock = clock or FakeClock()
    kwargs.setdefault("jitter", 0)
    return PoliteClient(session=session, sleep=clock.sleep, clock=clock.time, **kwargs), clock


@pytest.fixture
def live(monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv("PARMESTORE_ALLOW_NETWORK", "1")


def test_disabled_by_default():
    session = FakeSession([FakeResponse()])
    client, _ = make_client(session)
    with pytest.raises(NetworkDisabled):
        client.get("https://shop.example/item")
    assert session.calls == []


def test_ci_always_blocks(monkeypatch):
    monkeypatch.setenv("PARMESTORE_ALLOW_NETWORK", "1")
    monkeypatch.setenv("CI", "true")
    client, _ = make_client(FakeSession([FakeResponse()]))
    with pytest.raises(NetworkDisabled):
        client.get("https://shop.example/item")
    assert confirm_live(True, env={"CI": "true"}) is not None


def test_cli_needs_live_flag():
    assert "--live" in confirm_live(False, env={})
    for module in ("tracker.run", "gap_finder.scan"):
        result = subprocess.run([sys.executable, "-m", module], capture_output=True, text=True,
                                env={"PATH": "", "CI": ""})
        assert result.returncode == 2, module
        assert "--live" in result.stderr


def test_sends_clear_user_agent_and_timeout(live):
    session = FakeSession([FakeResponse(text="ok")])
    client, _ = make_client(session, timeout=(3, 9))
    assert client.get("https://shop.example/item").text == "ok"
    assert session.headers["User-Agent"] == USER_AGENT
    assert "Mozilla" not in USER_AGENT
    assert session.calls == [("https://shop.example/robots.txt", (3, 9)), ("https://shop.example/item", (3, 9))]


def test_robots_disallow_is_respected(live):
    session = FakeSession([FakeResponse()])
    client, _ = make_client(session)
    with pytest.raises(RobotsDisallowed):
        client.get("https://shop.example/private/page")
    assert [url for url, _ in session.calls] == ["https://shop.example/robots.txt"]
    assert isinstance(RobotsDisallowed("x"), requests.RequestException)


@pytest.mark.parametrize("robots,allowed", [
    (FakeResponse(status=404), True),            # no robots.txt: allowed
    (FakeResponse(status=503), False),           # server error: treat as disallowed
    (requests.ConnectionError("down"), False),   # unreachable: treat as disallowed
])
def test_robots_fetch_outcomes(live, robots, allowed):
    session = FakeSession([FakeResponse(text="page")], robots=robots)
    client, _ = make_client(session, retries=0)
    if allowed:
        assert client.get("https://shop.example/item").text == "page"
    else:
        with pytest.raises(RobotsDisallowed):
            client.get("https://shop.example/item")


def test_retries_with_exponential_backoff(live):
    session = FakeSession([requests.Timeout(), FakeResponse(status=503), FakeResponse(text="ok")])
    client, clock = make_client(session, min_interval=0, backoff=2)
    assert client.get("https://shop.example/item").text == "ok"
    assert clock.sleeps == [2, 4]


def test_retry_after_header_is_honoured(live):
    session = FakeSession([FakeResponse(status=429, headers={"Retry-After": "30"}), FakeResponse(text="ok")])
    client, clock = make_client(session, min_interval=0, backoff=2)
    client.get("https://shop.example/item")
    assert clock.sleeps == [30]


def test_gives_up_after_retries(live):
    session = FakeSession([FakeResponse(status=500)] * 3)
    client, clock = make_client(session, min_interval=0, retries=2, backoff=1)
    with pytest.raises(requests.HTTPError):
        client.get("https://shop.example/item")
    assert clock.sleeps == [1, 2]


def test_rate_limit_per_host(live):
    session = FakeSession([FakeResponse(), FakeResponse(), FakeResponse()])
    client, clock = make_client(session, min_interval=5)
    client.get("https://shop.example/a")  # robots.txt, then /a five seconds later
    client.get("https://shop.example/b")
    client.get("https://other.example/c")  # different host: only its own robots.txt wait
    assert clock.sleeps == [5, 5, 5]


class RecordingClient:
    def __init__(self):
        self.calls = []

    def get(self, url):
        self.calls.append(url)
        return FakeResponse(text="<html></html>")


def test_scrapers_go_through_the_polite_client(monkeypatch):
    client = RecordingClient()
    monkeypatch.setattr(http_client, "_default", client)
    from gap_finder.amazon_scraper import search_amazon_de
    from gap_finder.bol_scraper import scrape_bol_category
    from tracker.fetcher import fetch_bol_price

    assert search_amazon_de("lamp")["found"] is False
    assert scrape_bol_category("https://www.bol.com/nl/nl/l/keuken/", max_pages=1) == []
    assert fetch_bol_price("https://www.bol.com/nl/nl/p/x/1/")["price"] is None
    assert client.calls == [
        "https://www.amazon.de/s?k=lamp",
        "https://www.bol.com/nl/nl/l/keuken/?page=1",
        "https://www.bol.com/nl/nl/p/x/1/",
    ]
