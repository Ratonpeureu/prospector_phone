"""API HTTP : recherches, prospects, téléphones, exports, suppressions, appels, stats."""
import os

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, ORJSONResponse
from pydantic import BaseModel
from sqlalchemy import text

from app.core import db, get_db, settings, utcnow
from app.domain import (InvalidNumber, SearchCriteria, carrier_name, exclusion_predicates,
                        line_type, phone_predicates, prospect_predicates, to_e164)
from app.pipeline import launch, plan_sources, queries_for, unsupported_fields


def auth(x_api_key: str = Header(default="")) -> str:
    if settings().app_env == "development":
        return x_api_key or "dev"
    if x_api_key != settings().secret_key:
        raise HTTPException(401, "clé invalide")
    return "api"


app = FastAPI(title="Phone Discovery", version="3.0.0", default_response_class=ORJSONResponse)

searches = APIRouter(prefix="/v1/searches", tags=["searches"], dependencies=[Depends(auth)])
prospects = APIRouter(prefix="/v1/prospects", tags=["prospects"], dependencies=[Depends(auth)])
phones = APIRouter(prefix="/v1/phones", tags=["phones"], dependencies=[Depends(auth)])
exports = APIRouter(prefix="/v1/exports", tags=["exports"], dependencies=[Depends(auth)])
suppressions = APIRouter(prefix="/v1/suppressions", tags=["suppressions"], dependencies=[Depends(auth)])
calls = APIRouter(prefix="/v1/calls", tags=["calls"], dependencies=[Depends(auth)])
stats = APIRouter(prefix="/v1/stats", tags=["stats"], dependencies=[Depends(auth)])


# ============================== RECHERCHES ==============================

class SearchIn(SearchCriteria):
    label: str | None = None
    idempotency_key: str | None = None


@searches.post("", status_code=202)
def create_search(body: SearchIn):
    payload = body.model_dump(exclude={"label", "idempotency_key"}, mode="json")
    with db() as s:
        if body.idempotency_key:
            existing = s.execute(text("SELECT id FROM search_jobs WHERE idempotency_key=:k"),
                                 {"k": body.idempotency_key}).scalar()
            if existing:
                return {"job_id": str(existing), "deduplicated": True}
        job_id = s.execute(
            text("INSERT INTO search_jobs (label, criteria, idempotency_key) "
                 "VALUES (:l,:c,:k) RETURNING id"),
            {"l": body.label, "c": __import__("orjson").dumps(payload).decode(), "k": body.idempotency_key},
        ).scalar_one()
    launch(str(job_id))
    return {"job_id": str(job_id)}


@searches.post("/preview")
def preview_search(body: SearchCriteria):
    with db() as s:
        sources = plan_sources(s, body)
        detail, unsupported, tasks = [], set(), 0
        for src in sources:
            n = len(queries_for(body, src.capabilities))
            unsupported.update(unsupported_fields(body, src.capabilities))
            tasks += n
            detail.append({"slug": src.slug, "status": src.status, "tasks": n})
    return {"sources": detail, "total_tasks": min(tasks, body.max_tasks),
            "post_filtered_fields": sorted(unsupported)}


@searches.get("/{job_id}")
def get_search(job_id: str):
    with db() as s:
        row = s.execute(
            text("""SELECT id, label, status, criteria, planned_tasks, pending_tasks, failed_tasks,
                        raw_count, prospect_count, unsupported, error, created_at, finished_at
                    FROM search_jobs WHERE id=:i"""), {"i": job_id},

            
        ).mappings().one_or_none()
    if not row:
        raise HTTPException(404, "introuvable")
    return dict(row)


@searches.post("/{job_id}/cancel")
def cancel_search(job_id: str):
    with db() as s:
        s.execute(text("UPDATE search_jobs SET status='cancelled', finished_at=:t WHERE id=:i"),
                  {"t": utcnow(), "i": job_id})
    return {"cancelled": True}


@searches.post("/{job_id}/validate")
def validate_search(job_id: str):
    from app.tasks import validate_job
    validate_job.delay(job_id)
    return {"queued": True}


@searches.post("/{job_id}/cascade")
def cascade_search(job_id: str):
    from app.tasks import cascade_job
    cascade_job.delay(job_id)
    return {"queued": True}


@searches.get("/sources/all")
def list_sources():
    with db() as s:
        return [dict(r) for r in s.execute(text(
            "SELECT slug, display_name, family, status, disabled_reason, phone_reliability, "
            "capabilities FROM sources ORDER BY status, slug")).mappings()]


# ============================== PROSPECTS ==============================
@prospects.get("")
def list_prospects(q: str | None = None, region: str | None = None, dept: str | None = None,
                   naf: str | None = None, min_score: float = 0, exclude_dnc: bool = False,
                   page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=500)):
    c = SearchCriteria(keywords=["x"], domains=["x.fr"],
                       region_codes=[region] if region else [],
                       dept_codes=[dept] if dept else [], naf_codes=[naf] if naf else [],
                       min_score=min_score,
                       dnc_policy="exclude_listed" if exclude_dnc else "any")
    pp, a = prospect_predicates(c, "p")
    ph, b = phone_predicates(c, "pp")
    ex, d = exclusion_predicates(c, "p")
    name_sql = "TRUE"
    params = {**a, **b, **d, "limit": size, "offset": (page - 1) * size}
    if q:
        name_sql = "p.display_name ILIKE :q"
        params["q"] = f"%{q}%"
    where = f"{pp} AND {ph} AND {ex} AND {name_sql}"
    with db() as s:
        total = s.execute(
            text(f"SELECT count(DISTINCT p.id) FROM prospects p "
                 f"JOIN prospect_phones pp ON pp.prospect_id=p.id WHERE {where}"), params,
        ).scalar_one()
        rows = s.execute(
            text(f"""SELECT p.id, p.display_name, p.siret, p.naf_code, p.postal_code, p.city,
                            p.score, p.dnc, p.source_count,
                            (SELECT json_agg(json_build_object('e164', e164, 'type', type,
                                'validation', validation))
                             FROM prospect_phones x WHERE x.prospect_id=p.id) AS phones
                     FROM prospects p JOIN prospect_phones pp ON pp.prospect_id=p.id
                     WHERE {where}
                     GROUP BY p.id ORDER BY p.score DESC LIMIT :limit OFFSET :offset"""), params,
        ).mappings().all()
    return {"total": total, "items": [dict(r) for r in rows]}


@prospects.get("/{prospect_id}")
def get_prospect(prospect_id: str):
    with db() as s:
        row = s.execute(text("SELECT * FROM prospects WHERE id=:i"), {"i": prospect_id}).mappings().one_or_none()
        if not row:
            raise HTTPException(404, "introuvable")
        phones_rows = s.execute(
            text("SELECT e164, raw, type, carrier, validation, confidence, is_primary "
                 "FROM prospect_phones WHERE prospect_id=:i"), {"i": prospect_id},
        ).mappings().all()
    out = dict(row)
    out["phones"] = [dict(p) for p in phones_rows]
    return out


@prospects.post("/{prospect_id}/enrich")
def enrich(prospect_id: str):
    from app.tasks import enrich_prospect
    enrich_prospect.delay(prospect_id)
    return {"queued": True}


@prospects.post("/{prospect_id}/ban")
def check_ban(prospect_id: str):
    from app.tasks import validate_ban
    validate_ban.delay(prospect_id)
    return {"queued": True}


# ============================== TÉLÉPHONES ==============================

class Batch(BaseModel):
    numbers: list[str]


@phones.post("/normalize")
def normalize(body: Batch):
    ok, ko = [], []
    for raw in body.numbers[:2000]:
        try:
            e = to_e164(raw)
            ok.append({"raw": raw, "e164": e, "type": line_type(e), "carrier": carrier_name(e)})
        except InvalidNumber as exc:
            ko.append({"raw": raw, "error": str(exc)})
    return {"valid": ok, "invalid": ko}


@phones.post("/validate")
def validate(body: Batch):
    from app.tasks import validate_batch
    e164s = []
    for raw in body.numbers[:5000]:
        try:
            e164s.append(to_e164(raw))
        except InvalidNumber:
            pass
    if e164s:
        validate_batch.delay(e164s)
    return {"queued": len(e164s)}


# ============================== EXPORTS ==============================

class ExportIn(BaseModel):
    job_id: str
    criteria: dict


@exports.post("", status_code=202)
def create_export(body: ExportIn):
    SearchCriteria(**body.criteria)
    with db() as s:
        eid = s.execute(text("INSERT INTO exports (job_id, filters) VALUES (:j,:f) RETURNING id"),
                        {"j": body.job_id, "f": __import__("orjson").dumps(body.criteria).decode()}).scalar_one()
    from app.tasks import export_csv
    export_csv.delay(str(eid))
    return {"export_id": str(eid)}

@exports.get("")
def list_exports():
    with db() as s:
        rows = s.execute(text("SELECT id, job_id, status, row_count, created_at, finished_at "
                              "FROM exports ORDER BY created_at DESC LIMIT 100")).mappings().all()
    return [dict(r) for r in rows]


@exports.get("/{export_id}")
def export_status(export_id: str):
    with db() as s:
        row = s.execute(text("SELECT status, row_count FROM exports WHERE id=:i"),
                        {"i": export_id}).mappings().one_or_none()
    if not row:
        raise HTTPException(404, "introuvable")
    return dict(row)


@exports.get("/{export_id}/download")
def export_download(export_id: str):
    with db() as s:
        row = s.execute(text("SELECT file_path, status FROM exports WHERE id=:i"),
                        {"i": export_id}).mappings().one_or_none()
    if not row or row["status"] != "done" or not os.path.exists(row["file_path"]):
        raise HTTPException(404, "pas prêt")
    return FileResponse(row["file_path"], filename=os.path.basename(row["file_path"]), media_type="text/csv")


# ============================== SUPPRESSIONS ET APPELS ==============================

class SuppressionIn(BaseModel):
    e164: str
    reason: str = "manual"


@suppressions.post("")
def add_suppression(body: SuppressionIn):
    with db() as s:
        s.execute(text("INSERT INTO suppressions (e164, reason) VALUES (:e,:r)"),
                  {"e": body.e164, "r": body.reason})
        s.execute(text("UPDATE prospects SET is_suppressed=true WHERE id IN "
                       "(SELECT prospect_id FROM prospect_phones WHERE e164=:e)"), {"e": body.e164})
    return {"ok": True}


class CallIn(BaseModel):
    e164: str
    outcome: str


@calls.post("")
def log_call(body: CallIn):
    with db() as s:
        s.execute(text("INSERT INTO call_log (e164, outcome, prospect_id) "
                       "SELECT :e,:o,id FROM prospect_phones WHERE e164=:e"),
                  {"e": body.e164, "o": body.outcome})
    return {"ok": True}

@searches.get("")
def list_searches(limit: int = Query(50, ge=1, le=200)):
    with db() as s:
        rows = s.execute(text("""SELECT id, label, status, planned_tasks, pending_tasks, failed_tasks,
                                        raw_count, prospect_count, created_at, finished_at
                                 FROM search_jobs ORDER BY created_at DESC LIMIT :l"""),
                         {"l": limit}).mappings().all()
    return [dict(r) for r in rows]

# ============================== STATS ==============================

@stats.get("")
def get_stats():
    with db() as s:
        return {
            "prospects": s.execute(text("SELECT count(*) FROM prospects")).scalar_one(),
            "phones": s.execute(text("SELECT count(*) FROM prospect_phones")).scalar_one(),
            "by_validation": dict(s.execute(
                text("SELECT validation, count(*) FROM prospect_phones GROUP BY validation")).all()),
            "usage_today": [dict(r) for r in s.execute(text(
                "SELECT s.slug, u.calls, u.errors FROM provider_usage u "
                "JOIN sources s ON s.id=u.source_id WHERE u.day=CURRENT_DATE")).mappings()],
        }


@app.get("/health")
def health():
    return {"status": "ok"}

import re

config = APIRouter(prefix="/v1/config", tags=["config"], dependencies=[Depends(auth)])
ENV_FILE = os.getenv("ENV_FILE", ".env")
MASK = "••••"


def _f(key, label, group, secret=False, type="text", help=""):
    return {"key": key, "label": label, "group": group, "secret": secret, "type": type, "help": help}


CONFIG_FIELDS = [
    _f("DEFAULT_REGION", "Région par défaut", "Général", help="Code ISO utilisé pour normaliser les numéros (FR)"),
    _f("MAX_TASKS_HARD", "Plafond de tâches par job", "Général", type="number"),
    _f("JOB_SWEEP_SECONDS", "Intervalle du sweep (s)", "Général", type="number", help="Resynchronisation des jobs bloqués"),
    _f("HTTP_CACHE_TTL", "TTL du cache HTTP (s)", "Cache & crawl", type="number"),
    _f("CRAWL_TTL_FOUND", "TTL crawl : numéros trouvés (jours)", "Cache & crawl", type="number"),
    _f("CRAWL_TTL_EMPTY", "TTL crawl : rien trouvé (jours)", "Cache & crawl", type="number"),
    _f("CRAWL_TTL_DEAD", "TTL crawl : site mort (jours)", "Cache & crawl", type="number"),
    _f("INSEE_CLIENT_ID", "INSEE – Client ID", "Registres", True),
    _f("INSEE_CLIENT_SECRET", "INSEE – Client Secret", "Registres", True),
    _f("OPENCORPORATES_KEY", "OpenCorporates – clé", "Registres", True),
    _f("COMPANIES_HOUSE_KEY", "Companies House – clé", "Registres", True),
    _f("PAPPERS_KEY", "Pappers – clé (payant)", "Registres", True),
    _f("FOURSQUARE_KEY", "Foursquare – clé", "Annuaires", True),
    _f("TOMTOM_KEY", "TomTom – clé", "Annuaires", True),
    _f("BING_MAPS_KEY", "Bing Maps – clé", "Annuaires", True),
    _f("GOOGLE_PLACES_KEY", "Google Places – clé (payant)", "Annuaires", True),
    _f("TWILIO_SID", "Twilio – Account SID", "Validation HLR", True),
    _f("TWILIO_TOKEN", "Twilio – Auth Token", "Validation HLR", True),
    _f("SCRAPE_PROXIES", "Proxies de scraping", "Réseau", True, help="URLs séparées par des virgules"),
]
_ALLOWED = {f["key"]: f for f in CONFIG_FIELDS}


def _read_env() -> dict[str, str]:
    out = {}
    if os.path.exists(ENV_FILE):
        for ln in open(ENV_FILE, encoding="utf-8").read().splitlines():
            m = re.match(r"^\s*([A-Z0-9_]+)\s*=(.*)$", ln)
            if m:
                out[m.group(1)] = m.group(2).strip()
    return out


@config.get("")
def get_config():
    file_vals = _read_env()
    fields = []
    for f in CONFIG_FIELDS:
        v = file_vals.get(f["key"], str(getattr(settings(), f["key"].lower(), "") or ""))
        shown = (MASK + v[-4:] if len(v) > 4 else MASK) if (f["secret"] and v) else v
        fields.append({**f, "value": shown, "is_set": bool(v)})
    return {"env_file": ENV_FILE, "exists": os.path.exists(ENV_FILE), "fields": fields}


class ConfigIn(BaseModel):
    values: dict[str, str]


@config.put("")
def put_config(body: ConfigIn):
    updates = {}
    for k, v in body.values.items():
        f = _ALLOWED.get(k)
        if not f or "\n" in v or "\r" in v:
            continue
        if f["secret"] and v.startswith(MASK):
            continue
        updates[k] = v.strip()
    lines = open(ENV_FILE, encoding="utf-8").read().splitlines() if os.path.exists(ENV_FILE) else []
    seen, out = set(), []
    for ln in lines:
        m = re.match(r"^\s*([A-Z0-9_]+)\s*=", ln)
        if m and m.group(1) in updates:
            out.append(f"{m.group(1)}={updates[m.group(1)]}")
            seen.add(m.group(1))
        else:
            out.append(ln)
    out += [f"{k}={v}" for k, v in updates.items() if k not in seen]
    with open(ENV_FILE, "w", encoding="utf-8") as fh:
        fh.write("\n".join(out) + "\n")
    settings.cache_clear()
    return {"saved": sorted(updates), "restart_required": True}

for router in (searches, prospects, phones, exports, suppressions, calls, stats, config):
    app.include_router(router)
    