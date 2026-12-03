"""Socle provider + registre de classes."""
import abc
from datetime import date

from sqlalchemy import text

from app.core import db
from app.domain import Listing, Query
from app.net import RobotsDenied, get, post


class ProviderError(Exception):
    retryable = True


class RateLimited(ProviderError):
    pass


class AuthError(ProviderError):
    retryable = False


class QuotaExceeded(ProviderError):
    retryable = False


class BadResponse(ProviderError):
    pass


class BaseProvider(abc.ABC):
    slug: str = ""
    page_size: int = 20
    daily_cap: int | None = None

    def __init__(self) -> None:
        self.rate = 0.5
        self.burst = 2
        self.max_pages = 3

    def configure(self, rate: float, burst: int, max_pages: int, daily_cap: int | None) -> None:
        self.rate, self.burst, self.max_pages = rate, burst, max_pages
        self.daily_cap = daily_cap

    def quota_left(self) -> bool:
        if not self.daily_cap:
            return True
        with db() as s:
            used = s.execute(
                text("SELECT coalesce(u.calls,0) FROM provider_usage u JOIN sources s ON s.id = u.source_id "
                     "WHERE s.slug = :s AND u.day = :d"),
                {"s": self.slug, "d": date.today()},
            ).scalar_one_or_none() or 0
        return used < self.daily_cap

    def spend(self, ok: bool) -> None:
        with db() as s:
            s.execute(
                text("""INSERT INTO provider_usage (source_id, day, calls, errors)
                        SELECT id, :d, 1, :e FROM sources WHERE slug = :s
                        ON CONFLICT (source_id, day) DO UPDATE
                        SET calls = provider_usage.calls + 1,
                            errors = provider_usage.errors + :e"""),
                {"d": date.today(), "e": 0 if ok else 1, "s": self.slug},
            )

    def search(self, q: Query) -> list[Listing]:
        if not self.quota_left():
            raise QuotaExceeded(self.slug)
        out: list[Listing] = []
        for page in range(1, self.max_pages + 1):
            batch = self.fetch(q, page)
            if not batch:
                break
            out.extend(batch)
            if len(batch) < self.page_size:
                break
        return out

    def fetch(self, q: Query, page: int) -> list[Listing]:
        try:
            rows = self._fetch(q, page)
        except (AuthError, RateLimited, QuotaExceeded, RobotsDenied):
            self.spend(False)
            raise
        except Exception as exc:
            self.spend(False)
            raise BadResponse(str(exc)) from exc
        self.spend(True)
        return rows

    @abc.abstractmethod
    def _fetch(self, q: Query, page: int) -> list[Listing]: ...

    def http_get(self, url: str, **kw):
        return get(url, **kw)

    def http_post(self, url: str, **kw):
        return post(url, **kw)

    @staticmethod
    def check(resp, *, auth_codes=(401, 403)) -> dict:
        if resp.status_code in auth_codes:
            raise AuthError(str(resp.status_code))
        if resp.status_code == 429:
            raise RateLimited()
        if resp.status_code >= 400:
            raise BadResponse(str(resp.status_code))
        return resp.json()


def ods_escape(value: str) -> str:
    """Échappement pour un where OpenDataSoft (aucun binding côté API)."""
    return str(value).replace("'", "''")


def ods_location(postal_code: str | None, dept: str | None,
                 cp_field: str, dept_field: str) -> str | None:
    if postal_code:
        return f"{cp_field} LIKE '{ods_escape(postal_code)}%'"
    if dept:
        return f"{dept_field} = '{ods_escape(dept)}'"
    return None


def registry() -> dict[str, type[BaseProvider]]:
    from app.providers import crawl, places, registries

    return {
        **registries.CLASSES,
        **crawl.CLASSES,
        **places.CLASSES,
    }


def build(slug: str) -> BaseProvider:
    return registry()[slug]()