"""Domaine : critères, requêtes, annonces, canaux, normalisation, dédoublonnage,
scoring, filtres, préfixes, formes juridiques."""
import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum

import phonenumbers
from phonenumbers import NumberParseException, PhoneNumberType, carrier, region_code_for_number
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text

from app.core import db, settings


# ============================== CRITÈRES ==============================

class LineType(StrEnum):
    MOBILE = "mobile"
    FIXED = "fixed"
    VOIP = "voip"
    TOLLFREE = "tollfree"


class LegalForm(StrEnum):
    EI = "ei"; MICRO = "micro"; SARL = "sarl"; EURL = "eurl"
    SAS = "sas"; SASU = "sasu"; SA = "sa"; SCI = "sci"; SCP = "scp"; SNC = "snc"; ASSO = "asso"


class DncPolicy(StrEnum):
    ANY = "any"; CLEAR_ONLY = "clear_only"; EXCLUDE_LISTED = "exclude_listed"


class ValidationFloor(StrEnum):
    ANY = "any"; FORMAT = "format"; LOOKUP = "lookup"


class SearchCriteria(BaseModel):
    countries: list[str] = Field(default_factory=lambda: ["FR"], max_length=10)
    region_codes: list[str] = Field(default_factory=list, max_length=20)
    dept_codes: list[str] = Field(default_factory=list, max_length=100)
    insee_codes: list[str] = Field(default_factory=list, max_length=200)
    cities: list[str] = Field(default_factory=list, max_length=50)
    postal_codes: list[str] = Field(default_factory=list, max_length=500)
    postal_prefixes: list[str] = Field(default_factory=list, max_length=100)
    center_lat: float | None = Field(default=None, ge=-90, le=90)
    center_lon: float | None = Field(default=None, ge=-180, le=180)
    radius_m: int = Field(default=20000, ge=200, le=100000)

    keywords: list[str] = Field(default_factory=list, max_length=20)
    naf_codes: list[str] = Field(default_factory=list, max_length=50)
    naf_sections: list[str] = Field(default_factory=list, max_length=21)
    legal_forms: list[LegalForm] = Field(default_factory=list)
    employee_min: int | None = Field(default=None, ge=0, le=500000)
    employee_max: int | None = Field(default=None, ge=0, le=500000)
    created_after: str | None = None
    created_before: str | None = None

    domains: list[str] = Field(default_factory=list, max_length=2000)
    vat_numbers: list[str] = Field(default_factory=list, max_length=2000)

    dial_codes: list[str] = Field(default_factory=lambda: ["+33"], max_length=30)
    line_types: list[LineType] = Field(default_factory=list)
    carriers_include: list[str] = Field(default_factory=list, max_length=30)
    carriers_exclude: list[str] = Field(default_factory=list, max_length=30)
    prefix_include: list[str] = Field(default_factory=list, max_length=200)
    prefix_exclude: list[str] = Field(default_factory=list, max_length=200)
    exclude_premium: bool = True
    exclude_tollfree: bool = False

    require_website: bool = False
    require_siret: bool = False
    dnc_policy: DncPolicy = DncPolicy.ANY
    validation_floor: ValidationFloor = ValidationFloor.ANY
    min_score: float = Field(default=0, ge=0, le=100)
    min_sources: int = Field(default=1, ge=1, le=50)
    min_confidence: float = Field(default=0, ge=0, le=1)

    exclude_called_since_days: int | None = None
    exclude_list_ids: list[str] = Field(default_factory=list, max_length=50)

    include_sources: list[str] = Field(default_factory=list, max_length=80)
    exclude_sources: list[str] = Field(default_factory=list, max_length=80)
    include_statuses: list[str] = Field(default_factory=lambda: ["stable", "experimental"], max_length=3)

    max_prospects: int = Field(default=5000, ge=1, le=1_000_000)
    max_tasks: int = Field(default=600, ge=1, le=50_000)
    per_source_max_pages: int = Field(default=3, ge=1, le=20)

    @model_validator(mode="after")
    def _check(self):
        if self.employee_min and self.employee_max and self.employee_min > self.employee_max:
            raise ValueError("employee_min > employee_max")
        if (self.center_lat is None) != (self.center_lon is None):
            raise ValueError("center_lat et center_lon vont ensemble")
        if not any([self.keywords, self.naf_codes, self.naf_sections, self.domains, self.vat_numbers]):
            raise ValueError("au moins un mot-clé, un NAF, un domaine ou une TVA")
        if not any([self.region_codes, self.dept_codes, self.insee_codes, self.cities,
                    self.postal_codes, self.postal_prefixes, self.center_lat,
                    self.domains, self.vat_numbers]):
            raise ValueError("au moins un critère géographique, un domaine ou une TVA")
        for p in self.prefix_include + self.prefix_exclude:
            if not p.isdigit() or len(p) not in (2, 4, 6):
                raise ValueError(f"préfixe invalide: {p}")
        return self

    def as_dict(self) -> dict:
        return self.model_dump(mode="json")


@dataclass(slots=True)
class Query:
    keyword: str | None = None
    naf_codes: list[str] | None = None
    legal_forms: list[str] | None = None
    employee_min: int | None = None
    employee_max: int | None = None
    created_after: str | None = None
    created_before: str | None = None
    region: str | None = None
    dept: str | None = None
    insee: str | None = None
    city: str | None = None
    postal_code: str | None = None
    lat: float | None = None
    lon: float | None = None
    radius_m: int = 20000
    domain: str | None = None
    vat: str | None = None

    @property
    def where(self) -> str:
        return self.postal_code or self.city or self.dept or self.region or ""


@dataclass(slots=True)
class Listing:
    external_id: str
    phone_raw: str | None = None
    name: str | None = None
    legal_name: str | None = None
    siret: str | None = None
    siren: str | None = None
    naf_code: str | None = None
    legal_form: str | int | None = None
    employee_count: int | None = None
    revenue: int | None = None
    street: str | None = None
    postal_code: str | None = None
    city: str | None = None
    insee_code: str | None = None
    region_code: str | None = None
    dept_code: str | None = None
    country_code: str = "FR"
    lat: float | None = None
    lon: float | None = None
    website: str | None = None
    created_at: str | None = None
    channel: str = "regex"
    payload: dict = field(default_factory=dict)


# ============================== CANAUX ==============================

CHANNEL_CONFIDENCE = {
    "jsonld": 0.95, "microdata": 0.90, "tel_link": 0.85, "vcard": 0.85,
    "api": 0.80, "finess": 0.80, "sitemap": 0.70, "contact_page": 0.70,
    "osm": 0.70, "regex": 0.55, "search_snippet": 0.35,
    "archive": 0.40, "url_index": 0.25,
}


def channel_confidence(channel: str) -> float:
    return CHANNEL_CONFIDENCE.get(channel, 0.4)


# ============================== NORMALISATION ==============================

_SEP = re.compile(r"[^\d+]")
_EXT = re.compile(r"(?:poste|ext\.?|#)\s*(\d{1,6})", re.I)


class InvalidNumber(ValueError):
    pass


def _clean(raw: str) -> str:
    s = _EXT.sub("", raw.strip())
    s = _SEP.sub("", s)
    return "+" + s[2:] if s.startswith("00") else s


def to_e164(raw: str, region: str | None = None) -> str:
    candidate = _clean(raw)
    if not candidate:
        raise InvalidNumber(f"vide: {raw!r}")
    try:
        num = phonenumbers.parse(candidate, region or settings().default_region)
    except NumberParseException as exc:
        raise InvalidNumber(f"{raw!r}: {exc}") from exc
    if not phonenumbers.is_valid_number(num):
        raise InvalidNumber(f"invalide: {raw!r}")
    return phonenumbers.format_number(num, phonenumbers.PhoneNumberFormat.E164)


def line_type(e164: str) -> str:
    try:
        num = phonenumbers.parse(e164, None)
    except NumberParseException:
        return "unknown"
    return {
        PhoneNumberType.MOBILE: "mobile",
        PhoneNumberType.FIXED_LINE: "fixed",
        PhoneNumberType.FIXED_LINE_OR_MOBILE: "fixed",
        PhoneNumberType.TOLL_FREE: "tollfree",
        PhoneNumberType.PREMIUM_RATE: "premium",
        PhoneNumberType.VOIP: "voip",
    }.get(phonenumbers.number_type(num), "unknown")


def carrier_name(e164: str) -> str | None:
    try:
        return carrier.name_for_number(phonenumbers.parse(e164, None), "fr") or None
    except NumberParseException:
        return None


def country_of(e164: str) -> str:
    try:
        return region_code_for_number(phonenumbers.parse(e164, None)) or "FR"
    except NumberParseException:
        return "FR"


# ============================== DÉDOUBLONNAGE ==============================

_STOP = re.compile(r"\b(sarl|sas|sasu|eurl|sa|sci|scp|gie|ets|etablissements?|ste|societe)\b", re.I)
_NON = re.compile(r"[^a-z0-9]+")


def _slug(t: str | None) -> str:
    if not t:
        return ""
    x = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()
    return _NON.sub("", _STOP.sub(" ", x))


def fingerprint(name: str | None, postal_code: str | None, city: str | None) -> str:
    return hashlib.sha1("|".join([_slug(name), _slug(postal_code), _slug(city)]).encode()).hexdigest()


# ============================== FORMES JURIDIQUES ==============================

_legal_cache: dict[str, str] | None = None


def _legal_map() -> dict[str, str]:
    global _legal_cache
    if _legal_cache is None:
        with db() as s:
            _legal_cache = dict(s.execute(text("SELECT insee_code, form FROM legal_form_codes")).all())
    return _legal_cache


def resolve_legal_form(code) -> str | None:
    """Accepte un code INSEE (int ou str numérique) ou un libellé déjà normalisé."""
    if code is None or code == "":
        return None
    code = str(code).strip()
    if not code:
        return None
    if not code.isdigit():
        return code.lower()
    return _legal_map().get(code)


def invalidate_legal_forms() -> None:
    global _legal_cache
    _legal_cache = None


# ============================== PRÉFIXES / OPÉRATEURS ==============================

_range_cache: tuple[tuple[str, str, str], ...] | None = None
OPERATOR_ALIASES = {"orange": ["orange"], "sfr": ["sfr"], "bouygues": ["bouygues"], "free": ["free"]}


def _ranges() -> tuple[tuple[str, str, str], ...]:
    global _range_cache
    if _range_cache is None:
        with db() as s:
            rows = s.execute(text("SELECT prefix, operator, line_type FROM phone_ranges WHERE is_active")).all()
        _range_cache = tuple((r[0], r[1].lower(), r[2]) for r in rows)
    return _range_cache


def invalidate_ranges() -> None:
    global _range_cache
    _range_cache = None


def resolve_operator(e164: str) -> tuple[str, str] | None:
    digits = e164.lstrip("+")
    national = "0" + digits[2:] if digits.startswith("33") else digits
    for prefix, operator, ltype in _ranges():
        if national.startswith(prefix):
            return operator, ltype
    return None


def expand_carriers(names: list[str]) -> list[str]:
    wanted = {a for n in names for a in OPERATOR_ALIASES.get(n.lower(), [n.lower()])}
    return sorted({p for p, op, _ in _ranges() if op in wanted})


# ============================== SCORING ==============================

WEIGHTS = {
    "completeness": 0.25, "validation": 0.25, "reliability": 0.20,
    "freshness": 0.10, "reachability": 0.10, "agreement": 0.10,
}
VALIDATION_POINTS = {
    "lookup_ok": 1.0, "format_ok": 0.65, "pending": 0.4, "skipped": 0.3,
    "stale": 0.2, "lookup_ko": 0.15, "format_ko": 0.0,
}
COMPLETENESS_FIELDS = ("display_name", "street", "postal_code", "city", "naf_code", "website")
STALE_PENALTY = 0.6


def _clamp(v: float) -> float:
    return max(0.0, min(1.0, v))


def python_score(p: dict, phone: dict | None, age_days: int) -> Decimal:
    ph = phone or {}
    comp = sum(1 for f in COMPLETENESS_FIELDS if p.get(f)) / len(COMPLETENESS_FIELDS)
    val = VALIDATION_POINTS.get(ph.get("validation", "pending"), 0.3)
    fresh = _clamp(1.0 - age_days / 365)
    reach = 1.0 if ph.get("type") == "mobile" else 0.6 if ph.get("type") == "fixed" else 0.2
    rel = float(ph.get("reliability") or 0.3)
    agree = _clamp(float(ph.get("independent_sources") or 1) * 0.25)
    raw = (WEIGHTS["completeness"] * comp + WEIGHTS["validation"] * val
           + WEIGHTS["reliability"] * rel + WEIGHTS["freshness"] * fresh
           + WEIGHTS["reachability"] * reach + WEIGHTS["agreement"] * agree)
    if p.get("dnc") == "listed":
        raw *= 0.85
    if p.get("is_suppressed"):
        raw *= 0.5
    if p.get("ban_valid") is False:
        raw *= 0.85
    if ph.get("validation") == "stale":
        raw *= STALE_PENALTY
    return Decimal(round(_clamp(raw) * 100, 2))


def sql_score(p: str = "p", ph: str = "ph") -> str:
    comp = " + ".join(f"CASE WHEN {p}.{f} IS NOT NULL THEN 1 ELSE 0 END" for f in COMPLETENESS_FIELDS)
    val = (
        f"CASE WHEN {ph}.validation = 'lookup_ok' THEN {VALIDATION_POINTS['lookup_ok']} "
        f"WHEN {ph}.validation = 'format_ok' THEN {VALIDATION_POINTS['format_ok']} "
        f"WHEN {ph}.validation = 'pending' THEN {VALIDATION_POINTS['pending']} "
        f"WHEN {ph}.validation = 'skipped' THEN {VALIDATION_POINTS['skipped']} "
        f"WHEN {ph}.validation = 'stale' THEN {VALIDATION_POINTS['stale']} "
        f"WHEN {ph}.validation = 'lookup_ko' THEN {VALIDATION_POINTS['lookup_ko']} "
        f"ELSE {VALIDATION_POINTS['format_ko']} END"
    )
    reach = f"CASE WHEN {ph}.type = 'mobile' THEN 1.0 WHEN {ph}.type = 'fixed' THEN 0.6 ELSE 0.2 END"
    fresh = f"LEAST(1.0, GREATEST(0, 1.0 - (EXTRACT(EPOCH FROM (now() - {p}.last_seen_at)) / 86400.0) / 365.0))"
    agree = f"LEAST(1.0, coalesce({ph}.independent_sources,1) * 0.25)"
    raw = (
        f"{WEIGHTS['completeness']} * (({comp})::numeric / {len(COMPLETENESS_FIELDS)})"
        f" + {WEIGHTS['validation']} * {val}"
        f" + {WEIGHTS['reliability']} * coalesce({ph}.reliability, 0.3)"
        f" + {WEIGHTS['freshness']} * {fresh}"
        f" + {WEIGHTS['reachability']} * {reach}"
        f" + {WEIGHTS['agreement']} * {agree}"
    )
    return (
        f"ROUND(LEAST(1.0, GREATEST(0.0, ({raw})"
        f" * CASE WHEN {p}.dnc = 'listed' THEN 0.85 ELSE 1.0 END"
        f" * CASE WHEN {p}.is_suppressed THEN 0.5 ELSE 1.0 END"
        f" * CASE WHEN {p}.ban_valid IS FALSE THEN 0.85 ELSE 1.0 END"
        f" * CASE WHEN {ph}.validation = 'stale' THEN {STALE_PENALTY} ELSE 1.0 END)) * 100, 2)"
    )


# ============================== FILTRES ==============================

VALIDATION_FLOOR_SQL = {"format": "('format_ok','lookup_ok')", "lookup": "('lookup_ok')"}


def prospect_predicates(c: SearchCriteria, alias: str = "p") -> tuple[str, dict]:
    sql: list[str] = [f"{alias}.is_suppressed = false"]
    p: dict = {}

    def eq(col, key, values):
        sql.append(f"{alias}.{col} = ANY(:{key})")
        p[key] = values

    if c.countries:
        eq("country_code", "f_countries", c.countries)
    if c.region_codes:
        eq("region_code", "f_regions", c.region_codes)
    if c.dept_codes:
        eq("dept_code", "f_depts", c.dept_codes)
    if c.postal_codes:
        eq("postal_code", "f_cps", c.postal_codes)
    if c.postal_prefixes:
        parts = []
        for i, pref in enumerate(c.postal_prefixes):
            parts.append(f"{alias}.postal_code LIKE :f_pp{i}")
            p[f"f_pp{i}"] = f"{pref}%"
        sql.append("(" + " OR ".join(parts) + ")")
    if c.cities:
        sql.append(f"lower(unaccent({alias}.city)) = ANY(:f_cities)")
        p["f_cities"] = [x.lower() for x in c.cities]
    if c.insee_codes:
        eq("insee_code", "f_insee", c.insee_codes)
    if c.naf_codes:
        eq("naf_code", "f_naf", c.naf_codes)
    if c.naf_sections:
        eq("naf_section", "f_sec", c.naf_sections)
    if c.legal_forms:
        eq("legal_form", "f_forms", [f.value for f in c.legal_forms])

    # effectif : une valeur inconnue ne doit pas disqualifier
    if c.employee_min is not None:
        sql.append(f"({alias}.employee_count IS NULL OR {alias}.employee_count >= :f_emin)")
        p["f_emin"] = c.employee_min
    if c.employee_max is not None:
        sql.append(f"({alias}.employee_count IS NULL OR {alias}.employee_count <= :f_emax)")
        p["f_emax"] = c.employee_max

    if c.created_after:
        sql.append(f"{alias}.created_at >= :f_ca"); p["f_ca"] = c.created_after
    if c.created_before:
        sql.append(f"{alias}.created_at <= :f_cb"); p["f_cb"] = c.created_before
    if c.require_website:
        sql.append(f"{alias}.website IS NOT NULL")
    if c.require_siret:
        sql.append(f"{alias}.siret IS NOT NULL")
    if c.dnc_policy == "clear_only":
        sql.append(f"{alias}.dnc = 'clear'")
    elif c.dnc_policy == "exclude_listed":
        sql.append(f"{alias}.dnc <> 'listed'")
    if c.min_score:
        sql.append(f"{alias}.score >= :f_score"); p["f_score"] = c.min_score
    if c.min_sources > 1:
        sql.append(f"{alias}.source_count >= :f_src"); p["f_src"] = c.min_sources
    return " AND ".join(sql), p


def phone_predicates(c: SearchCriteria, alias: str = "pp") -> tuple[str, dict]:
    sql: list[str] = []
    p: dict = {}

    if c.dial_codes:
        parts = []
        for i, dc in enumerate(c.dial_codes):
            parts.append(f"{alias}.e164 LIKE :f_dc{i}")
            p[f"f_dc{i}"] = f"{dc}%"
        sql.append("(" + " OR ".join(parts) + ")")
    if c.line_types:
        sql.append(f"{alias}.type = ANY(:f_lt)"); p["f_lt"] = [t.value for t in c.line_types]
    if c.exclude_premium:
        sql.append(f"{alias}.type <> 'premium'")
    if c.exclude_tollfree:
        sql.append(f"{alias}.type <> 'tollfree'")
    if c.carriers_include:
        sql.append(f"{alias}.carrier = ANY(:f_cin)"); p["f_cin"] = c.carriers_include
    if c.carriers_exclude:
        sql.append(f"coalesce({alias}.carrier,'') <> ALL(:f_cex)"); p["f_cex"] = c.carriers_exclude
    if c.prefix_include:
        parts = []
        for i, pref in enumerate(c.prefix_include):
            parts.append(f"substring({alias}.e164 from 3 for {len(pref)}) = :f_pi{i}")
            p[f"f_pi{i}"] = pref
        sql.append("(" + " OR ".join(parts) + ")")
    if c.prefix_exclude:
        parts = []
        for i, pref in enumerate(c.prefix_exclude):
            parts.append(f"substring({alias}.e164 from 3 for {len(pref)}) = :f_pe{i}")
            p[f"f_pe{i}"] = pref
        sql.append("NOT (" + " OR ".join(parts) + ")")
    if c.min_confidence:
        sql.append(f"{alias}.confidence >= :f_conf"); p["f_conf"] = c.min_confidence

    floor = VALIDATION_FLOOR_SQL.get(c.validation_floor.value)
    if floor:
        sql.append(f"{alias}.validation IN {floor}")

    return (" AND ".join(sql) if sql else "TRUE"), p


def exclusion_predicates(c: SearchCriteria, alias: str = "p") -> tuple[str, dict]:
    sql: list[str] = []
    p: dict = {}
    if c.exclude_called_since_days:
        sql.append(
            f"NOT EXISTS (SELECT 1 FROM call_log cl JOIN prospect_phones cpp ON cpp.e164 = cl.e164 "
            f"WHERE cpp.prospect_id = {alias}.id AND cl.called_at > now() - make_interval(days => :f_called))"
        )
        p["f_called"] = c.exclude_called_since_days
    if c.exclude_list_ids:
        sql.append(
            f"NOT EXISTS (SELECT 1 FROM prospect_list_items pli "
            f"WHERE pli.prospect_id = {alias}.id AND pli.list_id = ANY(:f_lists))"
        )
        p["f_lists"] = c.exclude_list_ids
    return (" AND ".join(sql) if sql else "TRUE"), p


def accepts(listing: dict, phones: list[dict], c: SearchCriteria) -> tuple[bool, list[dict]]:
    """Filtrage en mémoire. Un effectif inconnu passe : l'absence n'est pas une exclusion."""
    if c.countries and listing.get("country_code") not in c.countries:
        return False, []
    pc = listing.get("postal_code") or ""
    if c.postal_prefixes and not any(pc.startswith(x) for x in c.postal_prefixes):
        return False, []
    if c.postal_codes and listing.get("postal_code") not in c.postal_codes:
        return False, []
    if c.cities and (listing.get("city") or "").lower() not in {x.lower() for x in c.cities}:
        return False, []
    if c.naf_codes and listing.get("naf_code") not in c.naf_codes:
        return False, []
    if c.legal_forms and listing.get("legal_form") not in {f.value for f in c.legal_forms}:
        return False, []

    ec = listing.get("employee_count")
    if c.employee_min is not None and ec is not None and ec < c.employee_min:
        return False, []
    if c.employee_max is not None and ec is not None and ec > c.employee_max:
        return False, []

    if c.require_website and not listing.get("website"):
        return False, []
    if c.require_siret and not listing.get("siret"):
        return False, []

    kept = []
    for ph in phones:
        e164, digits = ph["e164"], ph["e164"].lstrip("+")
        if c.dial_codes and not any(e164.startswith(d) for d in c.dial_codes):
            continue
        if c.prefix_include and not any(digits.startswith(x) for x in c.prefix_include):
            continue
        if c.prefix_exclude and any(digits.startswith(x) for x in c.prefix_exclude):
            continue
        if c.line_types and ph.get("type") not in {t.value for t in c.line_types}:
            continue
        if c.exclude_premium and ph.get("type") == "premium":
            continue
        if c.exclude_tollfree and ph.get("type") == "tollfree":
            continue
        if c.min_confidence and ph.get("confidence", 0) < c.min_confidence:
            continue
        kept.append(ph)
    return bool(kept), kept