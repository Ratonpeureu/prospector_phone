"""Modèle objet complet, aligné sur migrations/001_schema.sql."""
import uuid
from datetime import date, datetime

from sqlalchemy import (BigInteger, Boolean, Date, DateTime, ForeignKey, Integer,
                        Numeric, String, Text, UniqueConstraint)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.core import utcnow


class Base(DeclarativeBase):
    pass


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


class Source(Base):
    __tablename__ = "sources"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    slug: Mapped[str] = mapped_column(Text, unique=True)
    display_name: Mapped[str] = mapped_column(Text)
    family: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default="disabled")
    disabled_reason: Mapped[str | None] = mapped_column(Text)
    phone_reliability: Mapped[float] = mapped_column(Numeric(3, 2), default=0.3)
    identity_reliability: Mapped[float] = mapped_column(Numeric(3, 2), default=0.8)
    cost_per_call: Mapped[float] = mapped_column(Numeric(10, 4), default=0)
    rate_per_sec: Mapped[float] = mapped_column(Numeric(6, 3), default=0.5)
    burst: Mapped[int] = mapped_column(Integer, default=2)
    capabilities: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    max_pages: Mapped[int] = mapped_column(Integer, default=3)
    daily_cap: Mapped[int | None] = mapped_column(Integer)


class ProviderUsage(Base):
    __tablename__ = "provider_usage"
    source_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sources.id", ondelete="CASCADE"), primary_key=True
    )
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    calls: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[int] = mapped_column(Integer, default=0)


class SearchJob(Base):
    __tablename__ = "search_jobs"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    label: Mapped[str | None] = mapped_column(Text)
    criteria: Mapped[dict] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text, default="queued")
    pending_tasks: Mapped[int] = mapped_column(Integer, default=0)
    planned_tasks: Mapped[int] = mapped_column(Integer, default=0)
    failed_tasks: Mapped[int] = mapped_column(Integer, default=0)
    raw_count: Mapped[int] = mapped_column(Integer, default=0)
    prospect_count: Mapped[int] = mapped_column(Integer, default=0)
    unsupported: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    idempotency_key: Mapped[str | None] = mapped_column(Text, unique=True)


class JobSource(Base):
    __tablename__ = "job_sources"
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("search_jobs.id", ondelete="CASCADE"), primary_key=True
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sources.id"), primary_key=True
    )
    planned: Mapped[int] = mapped_column(Integer, default=0)
    executed: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)


class RawListing(Base):
    __tablename__ = "raw_listings"
    __table_args__ = (UniqueConstraint("job_id", "source_id", "external_id"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("search_jobs.id", ondelete="CASCADE")
    )
    source_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("sources.id"))
    external_id: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    phone_raw: Mapped[str | None] = mapped_column(Text)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Prospect(Base):
    __tablename__ = "prospects"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    fingerprint: Mapped[str] = mapped_column(Text, unique=True)
    display_name: Mapped[str | None] = mapped_column(Text)
    legal_name: Mapped[str | None] = mapped_column(Text)
    siret: Mapped[str | None] = mapped_column(Text)
    siren: Mapped[str | None] = mapped_column(Text)
    naf_code: Mapped[str | None] = mapped_column(Text)
    naf_section: Mapped[str | None] = mapped_column(String(1))
    legal_form: Mapped[str | None] = mapped_column(Text)
    employee_count: Mapped[int | None] = mapped_column(Integer)
    revenue: Mapped[int | None] = mapped_column(BigInteger)
    website: Mapped[str | None] = mapped_column(Text)
    website_state: Mapped[str] = mapped_column(Text, default="unknown")
    street: Mapped[str | None] = mapped_column(Text)
    postal_code: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(Text)
    insee_code: Mapped[str | None] = mapped_column(Text)
    region_code: Mapped[str | None] = mapped_column(Text)
    dept_code: Mapped[str | None] = mapped_column(Text)
    country_code: Mapped[str] = mapped_column(String(2), default="FR")
    lat: Mapped[float | None] = mapped_column(Numeric(9, 6))
    lon: Mapped[float | None] = mapped_column(Numeric(9, 6))
    source_count: Mapped[int] = mapped_column(Integer, default=0)
    ban_valid: Mapped[bool | None] = mapped_column(Boolean)
    score: Mapped[float] = mapped_column(Numeric(5, 2), default=0)
    dnc: Mapped[str] = mapped_column(Text, default="unknown")
    dnc_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_suppressed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    phones: Mapped[list["ProspectPhone"]] = relationship(
        back_populates="prospect", cascade="all, delete-orphan"
    )


class ProspectPhone(Base):
    __tablename__ = "prospect_phones"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    prospect_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("prospects.id", ondelete="CASCADE")
    )
    e164: Mapped[str] = mapped_column(Text, unique=True)
    raw: Mapped[str] = mapped_column(Text)
    country_code: Mapped[str] = mapped_column(String(2), default="FR")
    type: Mapped[str] = mapped_column(Text, default="unknown")
    carrier: Mapped[str | None] = mapped_column(Text)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    channel: Mapped[str] = mapped_column(Text, default="regex")
    confidence: Mapped[float] = mapped_column(Numeric(4, 3), default=0.4)
    reliability: Mapped[float] = mapped_column(Numeric(3, 2), default=0.3)
    independent_sources: Mapped[int] = mapped_column(Integer, default=1)
    validation: Mapped[str] = mapped_column(Text, default="pending")
    validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("sources.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    prospect: Mapped[Prospect] = relationship(back_populates="phones")


class DomainCrawl(Base):
    __tablename__ = "domain_crawl"
    domain: Mapped[str] = mapped_column(Text, primary_key=True)
    last_checked: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_due: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    http_status: Mapped[int | None] = mapped_column(Integer)
    phones: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    strategy: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float | None] = mapped_column(Numeric(4, 3))
    fail_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Export(Base):
    __tablename__ = "exports"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("search_jobs.id", ondelete="SET NULL")
    )
    filters: Mapped[dict] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(Text, default="queued")
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    file_path: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))