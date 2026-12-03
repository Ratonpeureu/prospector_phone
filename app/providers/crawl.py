"""Crawlers, archives, portails exposés. Identifiants stables via SHA-1."""
import json
import re

import orjson
from bs4 import BeautifulSoup

from app.core import stable_id
from app.domain import Listing, Query
from app.net import RobotsDenied
from app.providers import BaseProvider

CONTACT_PATHS = ["/contact", "/mentions-legales", "/nous-contacter", "/a-propos", "/legal", "/cgv"]
PHONE_RE = re.compile(r"(?:\+33|0)\s?[1-9](?:[\s.\-]?\d{2}){4}")
SITEMAP_LOC = re.compile(r"<loc>([^<]+)</loc>")
CONTACT_HINT = re.compile(r"contact|nous|joindre|tel|agence|mentions", re.I)
WAYBACK_HINT = re.compile(r"contact|mentions|annuaire", re.I)
CC_CDX = "https://index.commoncrawl.org/CC-MAIN-2024-51-index"
WB_CDX = "https://web.archive.org/cdx/search/cdx"
MAX_PHONES = 5


def _jsonld_phones(soup: BeautifulSoup) -> list[str]:
    found = []
    for tag in soup.select('script[type="application/ld+json"]'):
        try:
            data = orjson.loads(tag.string or "{}")
        except Exception:
            continue
        for node in (data if isinstance(data, list) else [data]):
            if isinstance(node, dict) and isinstance(node.get("telephone"), str):
                found.append(node["telephone"])
    return found


def _microdata_phones(soup: BeautifulSoup) -> list[str]:
    return [el.get("content") or el.get_text(strip=True)
            for el in soup.select('[itemprop="telephone"]') if el]


class SiteCrawler(BaseProvider):
    slug = "site_crawler"
    page_size = 1

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        if not q.domain:
            return []
        base = q.domain if q.domain.startswith("http") else f"https://{q.domain}"
        host = base.split("/")[2]
        collected: list[tuple[str, str]] = []

        for url in [base] + [base.rstrip("/") + p for p in CONTACT_PATHS]:
            try:
                resp = self.http_get(url, cache=False)
            except RobotsDenied:
                raise
            except Exception:
                continue
            if resp.status_code != 200:
                continue
            soup = BeautifulSoup(resp.text, "lxml")
            for v in _jsonld_phones(soup):
                collected.append((v, "jsonld"))
            for v in _microdata_phones(soup):
                collected.append((v, "microdata"))
            for a in soup.select('a[href^="tel:"]'):
                collected.append((a["href"][4:], "tel_link"))
            for v in PHONE_RE.findall(soup.get_text(" ", strip=True)):
                collected.append((v, "regex"))
            if collected:
                break

        seen, out = set(), []
        for value, channel in collected:
            if value in seen:
                continue
            seen.add(value)
            out.append(Listing(
                external_id=f"crawl:{host}:{stable_id(value)}", name=host, phone_raw=value,
                website=base, channel=channel, payload={"domain": base},
            ))
            if len(out) >= MAX_PHONES:
                break
        return out


class SitemapCrawler(BaseProvider):
    slug = "sitemap_crawler"
    page_size = 1

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        if not q.domain:
            return []
        base = q.domain if q.domain.startswith("http") else f"https://{q.domain}"
        try:
            xml = self.http_get(f"{base.rstrip('/')}/sitemap.xml", cache=False).text
        except Exception:
            return []
        out = []
        for u in [u for u in SITEMAP_LOC.findall(xml) if CONTACT_HINT.search(u)][:15]:
            try:
                html = self.http_get(u, cache=False).text
            except Exception:
                continue
            for ph in list(dict.fromkeys(PHONE_RE.findall(html)))[:2]:
                out.append(Listing(
                    external_id=f"sm:{stable_id(u)}:{stable_id(ph)}",
                    name=u.rsplit("/", 2)[-2], phone_raw=ph, website=u,
                    channel="sitemap", payload={"url": u},
                ))
        return out


class CommonCrawlUrl(BaseProvider):
    slug = "common_crawl_url"
    page_size = 1

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        if not q.domain:
            return []
        host_name = q.domain.replace("https://", "").replace("http://", "").split("/")[0]
        try:
            resp = self.http_get(CC_CDX, params={"url": f"*.{host_name}", "output": "json", "limit": 50},
                                 cache=False)
        except Exception:
            return []
        if resp.status_code != 200:
            return []
        out, seen = [], set()
        for line in resp.text.strip().splitlines():
            try:
                url = json.loads(line).get("url", "")
            except Exception:
                continue
            parts = url.split("/")
            if len(parts) < 3:
                continue
            h = parts[2]
            if h in seen:
                continue
            seen.add(h)
            out.append(Listing(
                external_id=f"ccurl:{stable_id(h)}", name=h, website=f"https://{h}",
                channel="url_index", payload={"url": url},
            ))
        return out[:20]


class Wayback(BaseProvider):
    slug = "wayback_cdx"
    page_size = 1

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        if not q.domain:
            return []
        host_name = q.domain.replace("https://", "").replace("http://", "").split("/")[0]
        try:
            text_body = self.http_get(
                WB_CDX,
                params={"url": f"{host_name}/*", "output": "json", "limit": 25,
                        "filter": "statuscode:200", "collapse": "urlkey"},
                cache=False,
            ).text
        except Exception:
            return []
        out = []
        for line in text_body.strip().splitlines()[1:]:
            try:
                rec = json.loads(line)
                ts, orig = rec[1], rec[2]
            except Exception:
                continue
            if not WAYBACK_HINT.search(orig):
                continue
            try:
                html = self.http_get(f"https://web.archive.org/web/{ts}id_/{orig}", cache=False).text
            except Exception:
                continue
            for ph in list(dict.fromkeys(PHONE_RE.findall(html)))[:2]:
                out.append(Listing(
                    external_id=f"wb:{host_name}:{stable_id(ph)}", name=host_name, phone_raw=ph,
                    website=f"https://{host_name}", channel="archive", payload={"archive": orig},
                ))
        return out


class ArcGis(BaseProvider):
    slug = "arcgis_rest"
    page_size = 500

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        if not q.domain:
            return []
        service = q.domain.replace("?f=json", "")
        try:
            layers = self.check(self.http_get(f"{service}?f=json", cache=False))
        except Exception:
            return []
        out = []
        for layer in (layers.get("layers") or [])[:5]:
            meta_url = f"{service.rstrip('/')}/{layer['id']}?f=json"
            try:
                meta = self.check(self.http_get(meta_url, cache=False))
            except Exception:
                continue
            names = [f["name"].lower() for f in meta.get("fields", [])]
            if not any(h in n for n in names for h in ("tel", "phone")):
                continue
            try:
                data = self.check(self.http_get(
                    meta_url.replace("?f=json", "") + "/query",
                    params={"where": "1=1", "outFields": "*", "returnGeometry": "false",
                            "f": "json", "resultRecordCount": self.page_size},
                    cache=False,
                ))
            except Exception:
                continue
            for f in data.get("features", []):
                a = f.get("attributes", {})
                phone = next((v for k, v in a.items() if "tel" in k.lower() and v), None)
                if not phone:
                    continue
                out.append(Listing(
                    external_id=f"arcgis:{layer['id']}:{stable_id(str(sorted(a.items())))}",
                    name=a.get("nom") or a.get("name"), phone_raw=str(phone),
                    street=a.get("adresse"), postal_code=a.get("cp"), city=a.get("ville"),
                    channel="api", payload=a,
                ))
        return out


class ElasticOpen(BaseProvider):
    slug = "elasticsearch_open"
    page_size = 100

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        if not q.domain:
            return []
        base = q.domain.rstrip("/")
        try:
            indices = self.check(self.http_get(f"{base}/_cat/indices?format=json", cache=False))
        except Exception:
            return []
        out = []
        for idx in indices[:15]:
            try:
                data = self.check(self.http_get(
                    f"{base}/{idx.get('index')}/_search",
                    params={"size": self.page_size, "from": (page - 1) * self.page_size}, cache=False,
                ))
            except Exception:
                continue
            for hit in data.get("hits", {}).get("hits", []):
                src = hit.get("_source", {})
                phone = next((v for v in src.values()
                              if isinstance(v, str) and PHONE_RE.fullmatch(v.strip())), None)
                if not phone:
                    continue
                out.append(Listing(
                    external_id=f"es:{stable_id(idx.get('index'), hit['_id'])}",
                    name=src.get("nom") or src.get("name"), phone_raw=phone,
                    street=src.get("adresse"), postal_code=src.get("cp"), city=src.get("ville"),
                    channel="api", payload=src,
                ))
        return out


CLASSES = {
    "site_crawler": SiteCrawler, "sitemap_crawler": SitemapCrawler,
    "common_crawl_url": CommonCrawlUrl, "wayback_cdx": Wayback,
    "arcgis_rest": ArcGis, "elasticsearch_open": ElasticOpen,
}