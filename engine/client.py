"""CourtListener API client: disk cache, persistent rate limits, 429 back-off."""
import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://www.courtlistener.com/api/rest/v4/"
LIMITS = [(60, 5), (3600, 50), (86400, 125)]  # (window in seconds, max calls)


class BudgetExhausted(Exception):
    """The daily quota is used up. Run again later: cached work is kept."""


def load_token(path=".env"):
    token = os.environ.get("COURTLISTENER_TOKEN", "")
    if not token and Path(path).exists():
        for line in Path(path).read_text().splitlines():
            if line.startswith("COURTLISTENER_TOKEN="):
                token = line.split("=", 1)[1].strip().strip("\"'")
    if not token:
        raise SystemExit("COURTLISTENER_TOKEN is missing. Copy .env.example to .env and add it.")
    return token


def wait_needed(calls, now, limits=LIMITS):
    """Seconds to wait so one more call stays inside every rolling window."""
    wait = 0
    for window, limit in limits:
        recent = sorted(t for t in calls if now - t < window)
        if len(recent) >= limit:
            wait = max(wait, recent[-limit] + window - now + 1)
    return wait


class Client:
    def __init__(self, token, cache_dir="cache", max_wait=3700):
        self.token, self.max_wait = token, max_wait
        self.cache = Path(cache_dir)
        self.cache.mkdir(exist_ok=True)
        self.log = self.cache / "request_log.json"

    def _calls(self):
        calls = json.loads(self.log.read_text()) if self.log.exists() else []
        return [t for t in calls if time.time() - t < 86400]

    def _pause(self, seconds):
        if seconds > self.max_wait:
            raise BudgetExhausted(f"API quota used up. Run again in about {seconds / 3600:.1f} h.")
        if seconds > 0:
            print(f"  rate limit: waiting {seconds:.0f}s", flush=True)
            time.sleep(seconds)

    def get(self, url, params=None):
        if params:
            url += "?" + urllib.parse.urlencode(params)
        if not url.startswith("http"):
            url = BASE + url
        # The token must never follow a link to another host.
        if not url.startswith(BASE):
            raise ValueError(f"Refusing to call {url}")
        path = self.cache / (hashlib.sha256(url.encode()).hexdigest()[:24] + ".json")
        if path.exists():
            return json.loads(path.read_text())["body"]
        for attempt in range(5):
            self._pause(wait_needed(self._calls(), time.time()))
            # ponytail: no file lock on the log, add one if runs ever overlap
            self.log.write_text(json.dumps(self._calls() + [time.time()]))
            request = urllib.request.Request(url, headers={
                "Authorization": f"Token {self.token}", "User-Agent": "patent-trigger-engine/0.1"})
            try:
                with urllib.request.urlopen(request, timeout=90) as response:
                    body = json.load(response)
            except urllib.error.HTTPError as error:
                if error.code == 429:
                    retry = error.headers.get("Retry-After", "")
                    self._pause(int(retry) + 1 if retry.isdigit() else 60 * 2 ** attempt)
                elif error.code >= 500:
                    self._pause(10 * 2 ** attempt)
                else:
                    raise SystemExit(f"API error {error.code} for {url}: {error.read()[:300]!r}")
                continue
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
                self._pause(10 * 2 ** attempt)
                continue
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps({"url": url, "fetched_at": time.time(), "body": body}))
            temp.replace(path)
            return body
        raise SystemExit(f"Gave up after 5 attempts: {url}")

    def pages(self, url, params=None):
        while url:
            body = self.get(url, params)
            yield from body["results"]
            url, params = body.get("next"), None
