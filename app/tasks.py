"""Tâches Celery. Le décrément n'a lieu qu'une fois, jamais pendant un retry."""
import csv
import os
from datetime import timedelta

from celery import Celery
from celery.signals import task_failure
from sqlalchemy import text

from app.core import db, log, settings, utcnow
from app.domain import InvalidNumber, Query, SearchCriteria, carrier_name, line_type, resolve_operator, to_e164
from app.pipeline import (MergeResult, attach_phones, merge, queries_for, sweep,
                          task_done, unsupported_fields)
from app.providers import AuthError, QuotaExceeded, RateLimited, build
from app.providers.registries import AnnuaireEntreprises

celery = Celery("discovery", broker=settings().celery_broker_url,
                backend=settings().celery_result_backend)

celery.conf.update(
    task_serializer="orjson", result_serializer="orjson", accept_content=["orjson"],
    timezone="Europe/Paris", enable_utc=True,
    task_acks_late=True, task_reject_on_worker_lost=True, worker_prefetch_multiplier=1,
    broker_transport_options={"visibility_timeout": 7200},
    task_routes={
        "tasks.discover.*": {"queue": "discovery"},
        "tasks.enrich.*": {"queue": "enrich"},
        "tasks.validate.*": {"queue": "validate"},
        "tasks.export.*": {"queue": "export"},
        "tasks.maint.*": {"queue": "maintenance"},
    },
    beat_schedule={
        "sweep": {"task": "tasks.maint.sweep", "schedule": float(settings().job_sweep_seconds)},
        "rescore": {"task": "tasks.maint.rescore", "schedule": 3600.0},
        "purge-raw": {"task": "tasks.maint.purge_raw", "schedule": 86400.0},
    },
)

EXPORT_DIR = os.getenv("EXPORT_DIR", "/data/exports")
BAN_API = "https://api-adresse.data.gouv.fr/search/"


@task_failure.connect
def _on_failure(sender=None, task_id=None, exception=None, **kw):
    log.error("task_failed", task=sender.name if sender else None, task_id=task_id, error=str(exception))


# ============================== DÉCOUVERTE ==============================

@celery.task(bind=True, name="tasks.discover.run_query", queue="discovery",
             max_retries=2, default_retry_delay=45)
def run_query(self, job_id: str, source_slug: str, query_idx: int) -> dict:
    """
    Règle de comptage : `consume` n'est vrai que si la tâche est réellement terminée.
    Un `self.retry()` lève, traverse le `finally` avec consume=False, et ne décrémente donc rien.
    """
    ok = False
    consume = False

    try:
        with db() as s:
            job = s.execute(text("SELECT criteria, status FROM search_jobs WHERE id=:i"),
                            {"i": job_id}).mappings().one_or_none()
            if not job or job["status"] == "cancelled":
                consume = True
                return {"skipped": "cancelled"}
            src = s.execute(
                text("""SELECT id, phone_reliability, rate_per_sec, burst, max_pages,
                               daily_cap, capabilities FROM sources WHERE slug=:s"""),
                {"s": source_slug},
            ).mappings().one()
            c = SearchCriteria(**job["criteria"])
            queries = queries_for(c, src["capabilities"])
            if query_idx >= len(queries):
                consume = True
                return {"skipped": "out_of_range"}
            q = queries[query_idx]

        provider = build(source_slug)
        provider.configure(float(src["rate_per_sec"]), src["burst"], src["max_pages"], src["daily_cap"])
        listings = provider.search(q)

        created = phones = rejected = 0
        with db() as s:
            for l in listings:
                s.execute(
                    text("""INSERT INTO raw_listings (job_id, source_id, external_id, payload, phone_raw)
                            VALUES (:j,:s,:e,:p,:ph)
                            ON CONFLICT (job_id, source_id, external_id) DO NOTHING"""),
                    {"j": job_id, "s": src["id"], "e": l.external_id,
                     "p": __import__("orjson").dumps(l.payload).decode(), "ph": l.phone_raw},
                )
                r: MergeResult = merge(s, job_id, source_slug,
                                       float(src["phone_reliability"]), l, c)
                created += r.created
                phones += r.phones
                rejected += r.rejected
            s.execute(text("UPDATE search_jobs SET raw_count = raw_count + :n WHERE id=:j"),
                      {"n": len(listings), "j": job_id})

        ok = True
        consume = True
        return {"fetched": len(listings), "created": created, "phones": phones, "rejected": rejected}

    except (AuthError, QuotaExceeded) as exc:
        # pas de retry inutile : la source est indisponible, on consomme la tâche
        log.warning("provider_unavailable", job=job_id, source=source_slug, error=str(exc))
        consume = True
        return {"error": str(exc)}

    except RateLimited as exc:
        if self.request.retries < self.max_retries:
            raise self.retry(exc=exc, countdown=120)
        log.warning("rate_limited_final", job=job_id, source=source_slug)
        consume = True
        return {"error": "rate_limited"}

    except Exception as exc:
        log.warning("query_failed", job=job_id, source=source_slug,
                    idx=query_idx, attempt=self.request.retries, error=str(exc))
        if self.request.retries < self.max_retries:
            raise self.retry(exc=exc, countdown=45 * (self.request.retries + 1))
        consume = True
        return {"error": str(exc)}

    finally:
        if consume:
            task_done(job_id, source_slug, ok)


# ============================== CRAWL ==============================

@celery.task(name="tasks.enrich.crawl_domain", queue="enrich", max_retries=1)
def crawl_domain(prospect_id: str, domain: str) -> dict:
    with db() as s:
        row = s.execute(
            text("SELECT phones, next_due FROM domain_crawl WHERE domain=:d"), {"d": domain}
        ).mappings().one_or_none()
        due = row is None or row["next_due"] is None or row["next_due"] <= utcnow()
        if row and not due:
            return {"cached": True,
                    "attached": attach_phones(prospect_id, list(row["phones"]), "contact_page")}
        stale = list(row["phones"]) if row else []

    try:
        listings = build("site_crawler").search(Query(domain=domain))
    except Exception:
        listings = []

    found = list(dict.fromkeys(l.phone_raw for l in listings if l.phone_raw))
    ttl = settings().crawl_ttl_found if found else settings().crawl_ttl_empty

    with db() as s:
        vanished = [p for p in stale if p not in found]
        if vanished:
            s.execute(
                text("UPDATE prospect_phones SET validation='stale', validated_at=:t "
                     "WHERE e164 = ANY(:p)"),
                {"p": vanished, "t": utcnow()},
            )
        s.execute(
            text("""INSERT INTO domain_crawl
                      (domain, last_checked, next_due, http_status, phones, strategy, confidence, fail_count)
                    VALUES (:d, :t, :due, :st, :ph, 'crawler', 0.70, 0)
                    ON CONFLICT (domain) DO UPDATE SET
                      last_checked=:t, next_due=:due, http_status=:st, phones=:ph,
                      fail_count = CASE WHEN :st = 200 THEN 0 ELSE domain_crawl.fail_count + 1 END"""),
            {"d": domain, "t": utcnow(), "due": utcnow() + timedelta(days=ttl),
             "st": 200 if found else 404, "ph": found},
        )

    return {"attached": attach_phones(prospect_id, found, "contact_page")}


# ============================== ENRICHISSEMENT ==============================

@celery.task(name="tasks.enrich.prospect", queue="enrich", max_retries=1)
def enrich_prospect(prospect_id: str) -> dict:
    with db() as s:
        p = s.execute(text("SELECT display_name, city FROM prospects WHERE id=:i"),
                      {"i": prospect_id}).mappings().one_or_none()
    if not p or not p["display_name"]:
        return {"skipped": True}

    try:
        listings = AnnuaireEntreprises().search(Query(keyword=p["display_name"], city=p["city"]))
    except Exception as exc:
        return {"error": str(exc)}
    if not listings:
        return {"updated": 0}

    l = listings[0]
    with db() as s:
        s.execute(
            text("""UPDATE prospects SET siret=COALESCE(siret,:siret), siren=COALESCE(siren,:siren),
                    naf_code=COALESCE(naf_code,:naf), website=COALESCE(website,:web),
                    website_state=CASE WHEN website IS NULL AND :web IS NOT NULL
                                       THEN 'discovered' ELSE website_state END,
                    street=COALESCE(street,:st), postal_code=COALESCE(postal_code,:cp),
                    city=COALESCE(city,:city), lat=COALESCE(lat,:lat), lon=COALESCE(lon,:lon),
                    updated_at=:t WHERE id=:i"""),
            {"siret": l.siret, "siren": l.siren, "naf": l.naf_code, "web": l.website,
             "st": l.street, "cp": l.postal_code, "city": l.city, "lat": l.lat, "lon": l.lon,
             "t": utcnow(), "i": prospect_id},
        )
    if l.website:
        crawl_domain.delay(prospect_id, l.website)
    return {"updated": 1}


@celery.task(name="tasks.enrich.cascade", queue="enrich")
def cascade_job(job_id: str, limit: int = 3000) -> dict:
    with db() as s:
        rows = s.execute(
            text("""SELECT DISTINCT p.id, p.website FROM job_prospects jp
                    JOIN prospects p ON p.id = jp.prospect_id
                    WHERE jp.job_id = :j AND p.website IS NOT NULL
                      AND NOT EXISTS (SELECT 1 FROM prospect_phones pp WHERE pp.prospect_id = p.id)
                    LIMIT :l"""),
            {"j": job_id, "l": limit},
        ).all()
    for pid, site in rows:
        crawl_domain.delay(str(pid), site)
    return {"queued": len(rows)}


# ============================== VALIDATION ==============================

@celery.task(name="tasks.validate.batch", queue="validate")
def validate_batch(e164s: list[str]) -> dict:
    """
    `to_e164` a déjà garanti la validité structurelle à l'ingestion : le statut de base
    est `format_ok`. La table ARCEP ne sert qu'à renseigner opérateur et type.
    """
    ok = 0
    with db() as s:
        for e164 in e164s:
            resolved = resolve_operator(e164)
            listed = s.execute(text("SELECT 1 FROM dnc_entries WHERE e164=:e"),
                               {"e": e164}).scalar() is not None
            s.execute(
                text("""UPDATE prospect_phones
                        SET validation='format_ok', validated_at=:t,
                            carrier=COALESCE(carrier, :c),
                            type=CASE WHEN type='unknown' AND :ty <> 'unknown'
                                      THEN :ty ELSE type END
                        WHERE e164=:e"""),
                {"t": utcnow(), "c": resolved[0] if resolved else carrier_name(e164),
                 "ty": line_type(e164), "e": e164},
            )
            s.execute(
                text("""UPDATE prospects SET dnc=:d, dnc_checked_at=:t
                        WHERE id IN (SELECT prospect_id FROM prospect_phones WHERE e164=:e)"""),
                {"d": "listed" if listed else "clear", "t": utcnow(), "e": e164},
            )
            ok += 1
    return {"ok": ok, "ko": 0}


@celery.task(name="tasks.validate.job", queue="validate")
def validate_job(job_id: str, limit: int = 20000) -> dict:
    with db() as s:
        rows = s.execute(
            text("""SELECT DISTINCT pp.e164 FROM job_prospects jp
                    JOIN prospect_phones pp ON pp.prospect_id = jp.prospect_id
                    WHERE jp.job_id = :j AND pp.validation = 'pending' LIMIT :l"""),
            {"j": job_id, "l": limit},
        ).scalars().all()
    return validate_batch(rows) if rows else {"ok": 0, "ko": 0}


@celery.task(name="tasks.validate.lookup", queue="validate")
def validate_lookup(job_id: str, limit: int = 500) -> dict:
    """HLR ciblé Twilio, réservé aux meilleurs scores du job."""
    from app.net import get as http_get

    if not settings().twilio_sid:
        return {"error": "twilio_non_configure"}
    provider = build("phone_lookup")

    with db() as s:
        rows = s.execute(
            text("""SELECT pp.e164 FROM job_prospects jp
                    JOIN prospect_phones pp ON pp.prospect_id = jp.prospect_id
                    JOIN prospects p ON p.id = jp.prospect_id
                    WHERE jp.job_id = :j AND pp.validation = 'format_ok'
                    ORDER BY p.score DESC LIMIT :l"""),
            {"j": job_id, "l": limit},
        ).scalars().all()

    checked = 0
    with db() as s:
        for e164 in rows:
            try:
                info = provider.lookup(e164)
            except Exception:
                continue
            status = "lookup_ok" if info["valid"] else "lookup_ko"
            s.execute(
                text("""UPDATE prospect_phones SET validation=:st, validated_at=:t,
                        carrier=COALESCE(:c, carrier) WHERE e164=:e"""),
                {"st": status, "t": utcnow(), "c": info.get("carrier"), "e": e164},
            )
            checked += 1
    return {"checked": checked}


@celery.task(name="tasks.validate.ban", queue="validate")
def validate_ban(prospect_id: str) -> dict:
    from app.net import get

    with db() as s:
        p = s.execute(text("SELECT street, postal_code, city FROM prospects WHERE id=:i"),
                      {"i": prospect_id}).mappings().one_or_none()
    if not p or not p["postal_code"]:
        return {"skipped": True}
    try:
        data = get(BAN_API, params={"q": f"{p['street'] or ''} {p['postal_code']} {p['city'] or ''}".strip(),
                                    "limit": 1}).json()
    except Exception:
        return {"error": "ban_unreachable"}
    valid = bool(data.get("features"))
    with db() as s:
        s.execute(text("UPDATE prospects SET ban_valid=:v, updated_at=:t WHERE id=:i"),
                  {"v": valid, "t": utcnow(), "i": prospect_id})
    return {"ban_valid": valid}


# ============================== EXPORT ==============================

@celery.task(name="tasks.export.finalize", queue="export")
def finalize(job_id: str) -> dict:
    from app.domain import exclusion_predicates, phone_predicates, prospect_predicates

    with db() as s:
        job = s.execute(text("SELECT criteria, failed_tasks FROM search_jobs WHERE id=:i"),
                        {"i": job_id}).mappings().one_or_none()
        if not job:
            return {"error": "not_found"}
        c = SearchCriteria(**job["criteria"])

        pp, a = prospect_predicates(c, "p")
        ph, b = phone_predicates(c, "pp")
        ex, d = exclusion_predicates(c, "p")
        params = {**a, **b, **d, "j": job_id}

        count = s.execute(
            text(f"""SELECT count(DISTINCT p.id) FROM job_prospects jp
                     JOIN prospects p ON p.id = jp.prospect_id
                     JOIN prospect_phones pp ON pp.prospect_id = p.id
                     WHERE jp.job_id = :j AND {pp} AND {ph} AND {ex}"""),
            params,
        ).scalar_one()

        status = "partial" if job["failed_tasks"] > 0 else "done"
        s.execute(text("UPDATE search_jobs SET status=:s, prospect_count=:c, finished_at=:t WHERE id=:i"),
                  {"s": status, "c": count, "t": utcnow(), "i": job_id})
    return {"prospects": count, "status": status}


@celery.task(name="tasks.export.csv", queue="export")
def export_csv(export_id: str) -> dict:
    from app.domain import exclusion_predicates, phone_predicates, prospect_predicates

    with db() as s:
        row = s.execute(text("SELECT job_id, filters FROM exports WHERE id=:i"),
                        {"i": export_id}).mappings().one_or_none()
        if not row:
            return {"error": "not_found"}
        s.execute(text("UPDATE exports SET status='running' WHERE id=:i"), {"i": export_id})
        c = SearchCriteria(**row["filters"])
        job_id = row["job_id"]

    pp, a = prospect_predicates(c, "p")
    ph, b = phone_predicates(c, "pp")
    ex, d = exclusion_predicates(c, "p")
    params = {**a, **b, **d, "j": job_id, "limit": c.max_prospects}

    os.makedirs(EXPORT_DIR, exist_ok=True)
    path = os.path.join(EXPORT_DIR, f"{export_id}.csv")
    n = 0
    with db() as s, open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["raison_sociale", "enseigne", "siret", "naf", "forme", "effectif",
                    "telephone", "type", "operateur", "validation", "principal",
                    "adresse", "cp", "ville", "site", "score", "dnc"])
        for r in s.execute(text(f"""
                SELECT p.legal_name, p.display_name, p.siret, p.naf_code, p.legal_form,
                       p.employee_count, pp.e164, pp.type, pp.carrier, pp.validation,
                       pp.is_primary, p.street, p.postal_code, p.city, p.website, p.score, p.dnc
                FROM job_prospects jp
                JOIN prospects p ON p.id = jp.prospect_id
                JOIN prospect_phones pp ON pp.prospect_id = p.id
                WHERE jp.job_id = :j AND {pp} AND {ph} AND {ex}
                ORDER BY p.score DESC, pp.is_primary DESC LIMIT :limit"""), params):
            w.writerow(r)
            n += 1
        s.execute(text("UPDATE exports SET status='done', row_count=:n, file_path=:p, "
                       "finished_at=:t WHERE id=:i"),
                  {"n": n, "p": path, "t": utcnow(), "i": export_id})
    return {"rows": n}


# ============================== ENTRETIEN ==============================

@celery.task(name="tasks.maint.sweep", queue="maintenance")
def sweep_task() -> dict:
    return {"resynced": sweep()}


@celery.task(name="tasks.maint.load_ranges", queue="maintenance")
def load_ranges(path: str) -> dict:
    from app.domain import invalidate_ranges

    n = 0
    with open(path, newline="", encoding="utf-8") as fh, db() as s:
        s.execute(text("CREATE TEMP TABLE ranges_tmp (LIKE phone_ranges INCLUDING ALL) ON COMMIT DROP"))
        for row in csv.reader(fh, delimiter=";"):
            if len(row) < 3 or not row[0].startswith("0"):
                continue
            s.execute(text("INSERT INTO ranges_tmp (prefix, operator, line_type) "
                           "VALUES (:p,:o,:t) ON CONFLICT DO NOTHING"),
                      {"p": row[0][:4], "o": row[1], "t": row[2]})
            n += 1
        if n:
            s.execute(text("DELETE FROM phone_ranges"))
            s.execute(text("INSERT INTO phone_ranges SELECT * FROM ranges_tmp"))
    invalidate_ranges()
    return {"loaded": n}


@celery.task(name="tasks.maint.load_legal_forms", queue="maintenance")
def load_legal_forms(path: str) -> dict:
    from app.domain import invalidate_legal_forms

    n = 0
    with open(path, newline="", encoding="utf-8") as fh, db() as s:
        for row in csv.reader(fh, delimiter=";"):
            if len(row) < 2:
                continue
            s.execute(text("INSERT INTO legal_form_codes (insee_code, form) VALUES (:c,:f) "
                           "ON CONFLICT (insee_code) DO UPDATE SET form=EXCLUDED.form"),
                      {"c": row[0], "f": row[1]})
            n += 1
    invalidate_legal_forms()
    return {"loaded": n}


@celery.task(name="tasks.maint.import_dnc", queue="maintenance")
def import_dnc(path: str) -> dict:
    n = skipped = 0
    with open(path, newline="", encoding="utf-8") as fh, db() as s:
        for row in csv.reader(fh):
            if not row or not row[0].strip():
                continue
            try:
                e164 = to_e164(row[0].strip())
            except InvalidNumber:
                skipped += 1
                continue
            s.execute(text("INSERT INTO dnc_entries (e164) VALUES (:e) ON CONFLICT DO NOTHING"),
                      {"e": e164})
            n += 1
    return {"imported": n, "skipped": skipped}


@celery.task(name="tasks.maint.rescore", queue="maintenance")
def rescore(limit: int = 20000) -> dict:
    from app.domain import sql_score

    expr = sql_score("p", "ph")
    with db() as s:
        s.execute(
            text(f"""UPDATE prospects p SET score = sub.s FROM (
                       SELECT p.id, {expr} AS s FROM prospects p
                       LEFT JOIN LATERAL (
                         SELECT validation, type, reliability, independent_sources
                         FROM prospect_phones WHERE prospect_id = p.id
                         ORDER BY is_primary DESC, confidence DESC LIMIT 1
                       ) ph ON TRUE
                       ORDER BY p.updated_at DESC LIMIT :l) sub
                     WHERE p.id = sub.id"""),
            {"l": limit},
        )
    return {"rescored": limit}


@celery.task(name="tasks.maint.purge_raw", queue="maintenance")
def purge_raw(days: int = 30) -> dict:
    with db() as s:
        n = s.execute(text("DELETE FROM raw_listings WHERE fetched_at < now() - make_interval(days => :d)"),
                      {"d": days}).rowcount
    return {"deleted": n}