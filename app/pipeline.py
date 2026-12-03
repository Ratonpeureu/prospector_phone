"""Planification, fusion, rattachement, comptage et finalisation des jobs."""
from dataclasses import dataclass

from sqlalchemy import select, text

from app.core import db, log, utcnow
from app.domain import (InvalidNumber, Listing, Query, SearchCriteria, accepts,
                        carrier_name, channel_confidence, country_of, fingerprint,
                        line_type, python_score, resolve_legal_form, to_e164)
from app.models import Prospect, Source

CAPABILITY_FIELDS = {
    "geo": ["region_codes", "dept_codes", "insee_codes", "cities", "postal_codes",
            "postal_prefixes", "center_lat", "center_lon", "radius_m"],
    "naf": ["naf_codes", "naf_sections"],
    "legal_form": ["legal_forms"],
    "employee": ["employee_min", "employee_max"],
    "created_date": ["created_after", "created_before"],
    "keyword": ["keywords"],
    "domain": ["domains"],
    "vat": ["vat_numbers"],
}
LOCALITY_LIMIT = 30
DOMAIN_LIMIT = 400


# ============================== PLANNER ==============================

def plan_sources(s, c: SearchCriteria) -> list[Source]:
    q = select(Source).where(Source.status.in_(c.include_statuses))
    if c.include_sources:
        q = q.where(Source.slug.in_(c.include_sources))
    if c.exclude_sources:
        q = q.where(Source.slug.notin_(c.exclude_sources))
    rows = list(s.execute(q).scalars())
    rows.sort(key=lambda src: (float(src.cost_per_call) > 0, -float(src.phone_reliability), src.slug))
    return rows


def unsupported_fields(c: SearchCriteria, capabilities: list[str]) -> list[str]:
    caps, payload, out = set(capabilities), c.as_dict(), []
    for cap, fields in CAPABILITY_FIELDS.items():
        if cap in caps:
            continue
        for f in fields:
            if payload.get(f) not in (None, [], "", 0, False):
                out.append(f)
    return out


def _localities(c: SearchCriteria) -> list[dict]:
    if c.postal_codes:
        return [{"postal_code": p} for p in c.postal_codes[:LOCALITY_LIMIT]]
    if c.postal_prefixes:
        return [{"postal_code": p} for p in c.postal_prefixes[:LOCALITY_LIMIT]]
    if c.cities:
        return [{"city": x} for x in c.cities[:LOCALITY_LIMIT]]
    if c.insee_codes:
        return [{"insee": x} for x in c.insee_codes[:LOCALITY_LIMIT]]
    if c.dept_codes:
        return [{"dept": x} for x in c.dept_codes[:LOCALITY_LIMIT]]
    if c.region_codes:
        return [{"region": x} for x in c.region_codes[:10]]
    if c.center_lat:
        return [{"lat": c.center_lat, "lon": c.center_lon}]
    return [{}]


def queries_for(c: SearchCriteria, capabilities: list[str]) -> list[Query]:
    """Une Query par domaine ou par TVA, jamais tronquée par max_pages."""
    caps = set(capabilities)
    if "domain" in caps:
        return [Query(domain=d) for d in c.domains[:DOMAIN_LIMIT]]
    if "vat" in caps:
        return [Query(vat=v) for v in c.vat_numbers[:DOMAIN_LIMIT]]

    localities = _localities(c) if "geo" in caps else [{}]
    terms = c.keywords if "keyword" in caps and c.keywords else [None]

    out: list[Query] = []
    for loc in localities:
        for term in terms:
            q = Query(radius_m=c.radius_m, keyword=term)
            if "geo" in caps:
                q.region = loc.get("region")
                q.dept = loc.get("dept")
                q.insee = loc.get("insee")
                q.city = loc.get("city")
                q.postal_code = loc.get("postal_code")
                q.lat = loc.get("lat")
                q.lon = loc.get("lon")
            if "naf" in caps:
                q.naf_codes = c.naf_codes
            if "legal_form" in caps:
                q.legal_forms = [f.value for f in c.legal_forms]
            if "employee" in caps:
                q.employee_min, q.employee_max = c.employee_min, c.employee_max
            if "created_date" in caps:
                q.created_after, q.created_before = c.created_after, c.created_before
            out.append(q)
    return out


# ============================== MERGE ==============================

@dataclass(slots=True)
class MergeResult:
    created: int = 0
    updated: int = 0
    phones: int = 0
    rejected: int = 0


def _upsert_prospect(s, fp: str, listing: Listing) -> tuple[str, bool]:
    row = s.execute(
        text("""INSERT INTO prospects (fingerprint, display_name, country_code)
                VALUES (:fp, :name, :cc)
                ON CONFLICT (fingerprint) DO UPDATE
                SET last_seen_at = now(), updated_at = now()
                RETURNING id, (xmax = 0) AS created"""),
        {"fp": fp, "name": listing.name, "cc": listing.country_code},
    ).one()
    return str(row.id), bool(row.created)


def merge(s, job_id: str, source_slug: str, phone_rel: float,
          listing: Listing, c: SearchCriteria) -> MergeResult:
    res = MergeResult()

    e164s: list[str] = []
    for raw in filter(None, [listing.phone_raw]):
        try:
            e164s.append(to_e164(raw, listing.country_code))
        except InvalidNumber:
            res.rejected += 1
    e164s = list(dict.fromkeys(e164s))
    if not e164s:
        res.rejected += 1
        return res

    conf = channel_confidence(listing.channel)
    phones_ctx = [{"e164": e, "type": line_type(e), "confidence": conf} for e in e164s]
    legal_form = resolve_legal_form(listing.legal_form)
    ctx = {
        "country_code": listing.country_code, "postal_code": listing.postal_code,
        "city": listing.city, "naf_code": listing.naf_code, "legal_form": legal_form,
        "employee_count": listing.employee_count, "website": listing.website, "siret": listing.siret,
    }
    ok, kept = accepts(ctx, phones_ctx, c)
    if not ok:
        res.rejected += 1
        return res
    e164s = [p["e164"] for p in kept]

    fp = fingerprint(listing.name, listing.postal_code, listing.city)
    prospect_id, created = _upsert_prospect(s, fp, listing)
    res.created += int(created)
    res.updated += int(not created)

    s.execute(
        text("""UPDATE prospects SET
                  legal_name = COALESCE(legal_name, :legal), siret = COALESCE(siret, :siret),
                  siren = COALESCE(siren, :siren), naf_code = COALESCE(naf_code, :naf),
                  naf_section = COALESCE(naf_section, :sec), legal_form = COALESCE(legal_form, :lf),
                  employee_count = COALESCE(employee_count, :emp), revenue = COALESCE(revenue, :rev),
                  website = COALESCE(website, :web), street = COALESCE(street, :street),
                  postal_code = COALESCE(postal_code, :cp), city = COALESCE(city, :city),
                  insee_code = COALESCE(insee_code, :insee), region_code = COALESCE(region_code, :reg),
                  dept_code = COALESCE(dept_code, :dept), lat = COALESCE(lat, :lat), lon = COALESCE(lon, :lon),
                  website_state = CASE WHEN website IS NULL AND :web IS NOT NULL
                                       THEN 'discovered' ELSE website_state END
                WHERE id = :id"""),
        {"legal": listing.legal_name, "siret": listing.siret, "siren": listing.siren,
         "naf": listing.naf_code, "sec": (listing.naf_code or "")[:1] or None,
         "lf": legal_form, "emp": listing.employee_count, "rev": listing.revenue,
         "web": listing.website, "street": listing.street, "cp": listing.postal_code,
         "city": listing.city, "insee": listing.insee_code, "reg": listing.region_code,
         "dept": listing.dept_code or (listing.postal_code or "")[:3] or None,
         "lat": listing.lat, "lon": listing.lon, "id": prospect_id},
    )

    for idx, e164 in enumerate(e164s):
        s.execute(
            text("""INSERT INTO prospect_phones
                      (prospect_id, e164, raw, country_code, type, carrier, is_primary,
                       channel, confidence, reliability, source_id)
                    SELECT :pid, :e, :raw, :cc, :ty, :car, :prim, :ch, :conf, :rel, id
                    FROM sources WHERE slug = :slug
                    ON CONFLICT (e164) DO UPDATE
                    SET independent_sources = prospect_phones.independent_sources
                        + CASE WHEN prospect_phones.source_id <> EXCLUDED.source_id THEN 1 ELSE 0 END,
                        confidence = GREATEST(prospect_phones.confidence, EXCLUDED.confidence)"""),
            {"pid": prospect_id, "e": e164, "raw": listing.phone_raw or e164,
             "cc": country_of(e164), "ty": line_type(e164), "car": carrier_name(e164),
             "prim": idx == 0, "ch": listing.channel, "conf": conf,
             "rel": phone_rel, "slug": source_slug},
        )
        res.phones += 1

    s.execute(
        text("""INSERT INTO prospect_sources (prospect_id, source_id)
                SELECT :p, id FROM sources WHERE slug = :s ON CONFLICT DO NOTHING"""),
        {"p": prospect_id, "s": source_slug},
    )
    s.execute(
        text("UPDATE prospects SET source_count = "
             "(SELECT count(*) FROM prospect_sources WHERE prospect_id = :p) WHERE id = :p"),
        {"p": prospect_id},
    )
    s.execute(
        text("""INSERT INTO job_prospects (job_id, prospect_id, source_id)
                SELECT :j, :p, id FROM sources WHERE slug = :s ON CONFLICT DO NOTHING"""),
        {"j": job_id, "p": prospect_id, "s": source_slug},
    )

    row = s.execute(
        text("""SELECT p.display_name, p.street, p.postal_code, p.city, p.naf_code, p.website,
                       p.dnc, p.is_suppressed, p.ban_valid,
                       pp.type, pp.validation, pp.reliability, pp.independent_sources
                FROM prospects p
                LEFT JOIN LATERAL (
                  SELECT type, validation, reliability, independent_sources
                  FROM prospect_phones WHERE prospect_id = p.id
                  ORDER BY is_primary DESC, confidence DESC LIMIT 1
                ) pp ON TRUE
                WHERE p.id = :i"""),
        {"i": prospect_id},
    ).mappings().one()
    s.execute(
        text("UPDATE prospects SET score = :s WHERE id = :i"),
        {"s": python_score(dict(row), dict(row) if row["type"] else None, 0), "i": prospect_id},
    )
    return res


# ============================== RATTACHEMENT ==============================

def attach_phones(prospect_id: str, raw_phones: list[str], channel: str) -> int:
    """Branche des numéros issus du crawl sur un prospect existant."""
    conf = channel_confidence(channel)
    n = 0
    with db() as s:
        src = s.execute(text("SELECT id FROM sources WHERE slug='site_crawler'")).scalar_one()
        for raw in raw_phones:
            try:
                e164 = to_e164(raw)
            except InvalidNumber:
                continue
            s.execute(
                text("""INSERT INTO prospect_phones
                          (prospect_id, e164, raw, country_code, type, carrier, is_primary,
                           channel, confidence, reliability, source_id)
                        VALUES (:p,:e,:r,:cc,:ty,:car,false,:ch,:conf,0.75,:src)
                        ON CONFLICT (e164) DO NOTHING"""),
                {"p": prospect_id, "e": e164, "r": raw, "cc": country_of(e164),
                 "ty": line_type(e164), "car": carrier_name(e164),
                 "ch": channel, "conf": conf, "src": src},
            )
            n += 1
    return n


# ============================== COMPTAGE ==============================

def task_done(job_id: str, source_slug: str, ok: bool) -> None:
    """Décrément unique. Appelé au succès ou à la tentative finale seulement."""
    with db() as s:
        remaining = s.execute(
            text("""UPDATE search_jobs
                    SET pending_tasks = GREATEST(pending_tasks - 1, 0),
                        failed_tasks = failed_tasks + :f, heartbeat_at = :t
                    WHERE id = :i AND status IN ('running','queued')
                    RETURNING pending_tasks"""),
            {"f": 0 if ok else 1, "t": utcnow(), "i": job_id},
        ).scalar_one_or_none()

        s.execute(
            text("""UPDATE job_sources
                    SET executed = executed + :e, failed = failed + :f
                    WHERE job_id = :j AND source_id = (SELECT id FROM sources WHERE slug = :s)"""),
            {"e": 1 if ok else 0, "f": 0 if ok else 1, "j": job_id, "s": source_slug},
        )

    if remaining == 0:
        from app.tasks import finalize
        finalize.delay(job_id)


def sweep() -> int:
    """Filet de sécurité : resynchronise les jobs dont le compteur a dérivé."""
    with db() as s:
        stale = s.execute(
            text("""SELECT id FROM search_jobs
                    WHERE status IN ('running','queued')
                      AND coalesce(heartbeat_at, started_at, created_at)
                          < now() - interval '15 minutes'"""),
        ).scalars().all()

        for job_id in stale:
            real = s.execute(
                text("""SELECT GREATEST(planned_tasks - coalesce(sum(executed + failed), 0), 0)
                        FROM job_sources WHERE job_id = :j"""),
                {"j": job_id},
            ).scalar_one()
            s.execute(
                text("UPDATE search_jobs SET pending_tasks = :p, heartbeat_at = :t WHERE id = :j"),
                {"p": real, "t": utcnow(), "j": job_id},
            )
            if real == 0:
                from app.tasks import finalize
                finalize.delay(str(job_id))
    if stale:
        log.info("jobs_resynced", count=len(stale))
    return len(stale)


# ============================== ORCHESTRATION ==============================

def launch(job_id: str) -> int:
    with db() as s:
        job = s.execute(text("SELECT criteria, status FROM search_jobs WHERE id=:i FOR UPDATE"),
                        {"i": job_id}).mappings().one_or_none()
        if not job or job["status"] != "queued":
            return 0

        c = SearchCriteria(**job["criteria"])
        sources = plan_sources(s, c)

        unsupported: set[str] = set()
        plan: list[tuple[str, int]] = []
        for src in sources:
            if len(plan) >= c.max_tasks:
                break
            qs = queries_for(c, src.capabilities)[: c.max_tasks - len(plan)]
            unsupported.update(unsupported_fields(c, src.capabilities))
            s.execute(
                text("INSERT INTO job_sources (job_id, source_id, planned) VALUES (:j,:s,:n) "
                     "ON CONFLICT DO NOTHING"),
                {"j": job_id, "s": src.id, "n": len(qs)},
            )
            plan.extend((src.slug, i) for i in range(len(qs)))

        s.execute(
            text("""UPDATE search_jobs SET status='running', started_at=:t, heartbeat_at=:t,
                    planned_tasks=:n, pending_tasks=:n, unsupported=:u WHERE id=:i"""),
            {"t": utcnow(), "n": len(plan), "u": sorted(unsupported), "i": job_id},
        )

    from app.tasks import run_query
    for slug, idx in plan:
        run_query.delay(job_id, slug, idx)

    log.info("job_launched", job_id=job_id, tasks=len(plan), unsupported=sorted(unsupported))
    return len(plan)