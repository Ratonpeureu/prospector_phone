"""Couche réseau : politesse par hôte, robots, proxies optionnels, client partagé."""
import hashlib
import random
import time
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from app.core import conn, settings

UAS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15",
]

_TOKEN_LUA = """
local key, rate, burst, now = KEYS[1], tonumber(ARGV[1]), tonumber(ARGV[2]), tonumber(ARGV[3])
local d = redis.call('HMGET', key, 't', 'ts')
local tokens = tonumber(d[1]) or burst
local ts = tonumber(d[2]) or now
tokens = math.min(burst, tokens + (now - ts) * rate)
redis.call('HMSET', key, 't', tokens - 1, 'ts', now)
redis.call('EXPIRE', key, 180)
if tokens >= 1 then return 1 end
return 0
"""


class RobotsDenied(Exception):
    """Distinct d'une erreur réseau : ne doit jamais être retenté."""


def host(url: str) -> str:
    return urlparse(url).netloc.lower()


def _rate_params(h: str) -> tuple[float, int]:
    if conn().get(f"pen:{h}"):
        return 0.15, 1
    override = conn().hgetall(f"rate:{h}")
    return float(override.get("rate", 0.7)), int(override.get("burst", 2))


def acquire(url: str) -> None:
    h = host(url)
    rate, burst = _rate_params(h)
    while not conn().eval(_TOKEN_LUA, 1, f"pol:{h}", rate, burst, time.time()):
        time.sleep(0.2)


def penalize(url: str, seconds: int = 900) -> None:
    conn().setex(f"pen:{host(url)}", seconds, "1")


def learn_rate(url: str, rate: float, burst: int) -> None:
    conn().hset(f"rate:{host(url)}", mapping={"rate": rate, "burst": burst})


def robots_allowed(url: str) -> bool:
    h = host(url)
    cached = conn().get(f"robots:{h}")
    if cached is None:
        try:
            r = httpx.get(f"https://{h}/robots.txt", timeout=8, follow_redirects=True)
            cached = r.text if r.status_code == 200 else ""
        except Exception:
            cached = ""
        conn().setex(f"robots:{h}", 86400, cached)
    if not cached:
        return True
    rp = RobotFileParser()
    rp.parse(cached.splitlines())
    return rp.can_fetch("*", url)


_proxy_cursor = 0


def next_proxy() -> str | None:
    global _proxy_cursor
    pool = [p for p in settings().scrape_proxies.split(",") if p]
    if not pool:
        return None
    _proxy_cursor = (_proxy_cursor + 1) % len(pool)
    return pool[_proxy_cursor]


_client: httpx.Client | None = None


def client() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(
            http2=True,
            follow_redirects=True,
            timeout=httpx.Timeout(30.0, connect=10.0),
            limits=httpx.Limits(max_connections=150, max_keepalive_connections=60),
            headers={"Accept-Language": "fr-FR,fr;q=0.9", "Accept-Encoding": "gzip, br, deflate"},
        )
    return _client


def cache_key(url: str, params: dict | None, auth: str | None) -> str:
    raw = "|".join([url, repr(sorted((params or {}).items())), auth or ""])
    return "http:" + hashlib.sha1(raw.encode()).hexdigest()


def get(url: str, *, params=None, headers=None, auth=None, cache=True,
        check_robots=True, use_proxy=False, retries=3) -> httpx.Response:
    key = cache_key(url, params, auth)
    if cache:
        hit = conn().get(key)
        if hit is not None:
            return httpx.Response(200, content=hit.encode(), request=httpx.Request("GET", url))

    if check_robots and not robots_allowed(url):
        raise RobotsDenied(url)

    hdrs = {"User-Agent": random.choice(UAS), **(headers or {})}
    proxies = next_proxy() if use_proxy else None
    last = ""

    for attempt in range(retries):
        acquire(url)
        try:
            resp = client().get(url, params=params, headers=hdrs, proxy=proxies)
        except httpx.HTTPError as exc:
            last = str(exc)
            penalize(url, 60 * (attempt + 1))
            continue
        if resp.status_code == 429:
            penalize(url)
            continue
        if resp.status_code >= 500:
            last = str(resp.status_code)
            continue
        if resp.status_code == 200 and cache:
            conn().setex(key, settings().http_cache_ttl, resp.text)
        return resp

    raise httpx.HTTPError(f"échec {url} ({last})")


def post(url: str, *, json=None, data=None, headers=None, use_proxy=False) -> httpx.Response:
    acquire(url)
    resp = client().post(
        url, json=json, data=data, proxy=next_proxy() if use_proxy else None,
        headers={"User-Agent": random.choice(UAS), **(headers or {})},
    )
    if resp.status_code == 429:
        penalize(url)
    return resp


def get_json(url: str, **kw) -> dict:
    return get(url, **kw).json()