"""Configuration, journalisation, horloge, identifiants, accès Postgres et Redis."""
import hashlib
import structlog
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache

import redis
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "production"
    secret_key: str = "change-me"
    database_url: str = "postgresql+psycopg://discovery:discovery@localhost:5432/discovery"
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"

    default_region: str = "FR"
    http_cache_ttl: int = 1800
    job_sweep_seconds: int = 300
    crawl_ttl_found: int = 90
    crawl_ttl_empty: int = 180
    crawl_ttl_dead: int = 365
    max_tasks_hard: int = 50_000

    insee_client_id: str = ""
    insee_client_secret: str = ""
    opencorporates_key: str = ""
    companies_house_key: str = ""
    foursquare_key: str = ""
    tomtom_key: str = ""
    bing_maps_key: str = ""
    pappers_key: str = ""
    google_places_key: str = ""
    twilio_sid: str = ""
    twilio_token: str = ""
    scrape_proxies: str = ""


@lru_cache
def settings() -> Settings:
    return Settings()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def stable_id(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts if p is not None).encode()).hexdigest()[:16]


structlog.configure(
    processors=[
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.JSONRenderer(),
    ],
    cache_logger_on_first_use=True,
)
log = structlog.get_logger("discovery")


engine = create_engine(
    settings().database_url,
    pool_size=15,
    max_overflow=30,
    pool_pre_ping=True,
    pool_recycle=1800,
    future=True,
)
Session = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)

_redis_pool: redis.ConnectionPool | None = None


def conn() -> redis.Redis:
    global _redis_pool
    if _redis_pool is None:
        _redis_pool = redis.ConnectionPool.from_url(
            settings().redis_url, decode_responses=True, max_connections=100
        )
    return redis.Redis(connection_pool=_redis_pool)


@contextmanager
def db():
    s = Session()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def get_db():
    s = Session()
    try:
        yield s
    finally:
        s.close()