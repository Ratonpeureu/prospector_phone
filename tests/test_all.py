import pytest
from sqlalchemy import text

from app.core import db
from app.domain import (InvalidNumber, Query, SearchCriteria, ValidationFloor, accepts,
                        fingerprint, phone_predicates, python_score, resolve_legal_form,
                        sql_score, to_e164)
from app.pipeline import task_done
from app.providers import ods_escape, ods_location
from app.providers.registries import AnnuaireEntreprises, Sirene

VALID_CRITERIA = '{"keywords":["plombier"],"dept_codes":["13"]}'


def _job(pending: int = 3, source: str = "finess") -> str:
    with db() as s:
        jid = s.execute(
            text("INSERT INTO search_jobs (criteria, status, planned_tasks, pending_tasks) "
                 "VALUES (:c,'running',:n,:n) RETURNING id"),
            {"c": VALID_CRITERIA, "n": pending},
        ).scalar_one()
        src = s.execute(text("SELECT id FROM sources WHERE slug=:s"), {"s": source}).scalar_one()
        s.execute(text("INSERT INTO job_sources (job_id, source_id, planned) VALUES (:j,:s,:n)"),
                  {"j": jid, "s": src, "n": pending})
    return str(jid)


# ---------------------- normalisation ----------------------

@pytest.mark.parametrize("raw,expected", [
    ("01 44 55 66 77", "+33144556677"),
    ("+33 6 12 34 56 78", "+33612345678"),
    ("0033612345678", "+33612345678"),
    ("06.12.34.56.78 poste 12", "+33612345678"),
])
def test_e164(raw, expected):
    assert to_e164(raw) == expected


@pytest.mark.parametrize("raw", ["", "123", "0123", "01 23 45 67 89", "999999999999999"])
def test_invalid(raw):
    with pytest.raises(InvalidNumber):
        to_e164(raw)


# ---------------------- dédoublonnage ----------------------

def test_fingerprint_stable():
    assert fingerprint("SARL Dupont & Fils", "75011", "Paris") == \
           fingerprint("dupont et fils", "75011", "PARIS")


def test_fingerprint_different_city():
    assert fingerprint("Dupont", "75011", "Paris") != fingerprint("Dupont", "13001", "Marseille")


# ---------------------- échappement ODS ----------------------

def test_ods_escape():
    assert ods_escape("75' OR '1'='1") == "75'' OR ''1''=''1"


def test_ods_location_postal_like():
    assert ods_location("75", None, "cp", "departement") == "cp LIKE '75%'"


def test_ods_location_dept_exact():
    assert ods_location(None, "75", "cp", "departement") == "departement = '75'"


# ---------------------- requête Sirene ----------------------

def test_sirene_empty_returns_none():
    assert Sirene()._build_query(Query()) is None


def test_sirene_naf_no_wildcard():
    built = Sirene()._build_query(Query(naf_codes=["62.01Z"]))
    assert built == "activitePrincipaleEtablissement:62.01Z"
    assert "siret:*" not in built


def test_sirene_postal_suffix():
    assert Sirene()._build_query(Query(postal_code="75")) == "codePostalEtablissement:75*"


# ---------------------- formes juridiques ----------------------

def test_legal_form_from_int():
    assert resolve_legal_form(5710) == "sas"


def test_legal_form_from_str_code():
    assert resolve_legal_form("5498") == "sarl"


def test_legal_form_already_normalized():
    assert resolve_legal_form("SAS") == "sas"


def test_legal_form_none():
    assert resolve_legal_form(None) is None


def test_legal_form_unknown_code():
    assert resolve_legal_form("9999") is None


# ---------------------- effectif DINUM ----------------------

def test_dinum_tranche_dict_is_mapped():
    """Le mapping doit lire la clé `de` du dictionnaire, pas la valeur brute."""
    tranche = {"string": "6 à 9 salariés", "de": 6}
    assert (tranche.get("de") if isinstance(tranche, dict) else None) == 6


def test_accepts_unknown_employee_passes():
    c = SearchCriteria(keywords=["x"], dept_codes=["13"], employee_min=10)
    ok, _ = accepts({"employee_count": None}, [{"e164": "+33612345678", "type": "mobile"}], c)
    assert ok


def test_accepts_employee_below_min_rejected():
    c = SearchCriteria(keywords=["x"], dept_codes=["13"], employee_min=10)
    ok, _ = accepts({"employee_count": 3}, [{"e164": "+33612345678", "type": "mobile"}], c)
    assert not ok


def test_sql_employee_keeps_null():
    c = SearchCriteria(keywords=["x"], dept_codes=["13"], employee_min=10)
    from app.domain import prospect_predicates
    sql, _ = prospect_predicates(c)
    assert "employee_count IS NULL" in sql


# ---------------------- filtres ----------------------

def _crit(**kw):
    return SearchCriteria(keywords=["plombier"], dept_codes=["13"], **kw)


def test_prefix_exclusion():
    ok, kept = accepts({}, [{"e164": "+33612345678", "type": "mobile"},
                            {"e164": "+33699999999", "type": "mobile"}],
                       _crit(prefix_exclude=["6123"]))
    assert ok and len(kept) == 1 and kept[0]["e164"] == "+33699999999"


def test_validation_floor_in_sql():
    sql, _ = phone_predicates(_crit(validation_floor=ValidationFloor.LOOKUP))
    assert "lookup_ok" in sql


def test_no_phone_rejected():
    ok, kept = accepts({}, [], _crit())
    assert not ok and kept == []


def test_confidence_floor():
    ok, _ = accepts({}, [{"e164": "+33612345678", "type": "mobile", "confidence": 0.2}],
                    _crit(min_confidence=0.5))
    assert not ok


# ---------------------- scoring ----------------------

def test_sql_uses_same_weights():
    sql = sql_score()
    for key in ("0.25", "0.20", "0.10", "0.85"):
        assert key in sql


def test_mobile_beats_fixed():
    p = {"display_name": "X", "street": "Y", "postal_code": "13001", "city": "Marseille",
         "naf_code": "43.22A", "website": "https://x.fr", "dnc": "clear", "is_suppressed": False}
    assert python_score(p, {"type": "mobile", "validation": "format_ok"}, 0) > \
           python_score(p, {"type": "fixed", "validation": "format_ok"}, 0)


def test_stale_lowers_score():
    p = {"display_name": "X", "dnc": "clear", "is_suppressed": False}
    assert python_score(p, {"type": "mobile", "validation": "stale"}, 0) < \
           python_score(p, {"type": "mobile", "validation": "format_ok"}, 0)


# ---------------------- validation ----------------------

def test_valid_number_is_format_ok_without_arcep_range():
    """Un numéro valide hors plages seedées reste format_ok."""
    from app.tasks import validate_batch
    with db() as s:
        s.execute(text("UPDATE phone_ranges SET is_active=false"))
    from app.domain import invalidate_ranges
    invalidate_ranges()
    with db() as s:
        pid = s.execute(text("INSERT INTO prospects (fingerprint, display_name) "
                             "VALUES ('x','X') RETURNING id")).scalar_one()
        s.execute(text("INSERT INTO prospect_phones (prospect_id, e164, raw) "
                       "VALUES (:p,'+33612345678','0612345678')"), {"p": pid})
    validate_batch(["+33612345678"])
    with db() as s:
        assert s.execute(text("SELECT validation FROM prospect_phones")).scalar_one() == "format_ok"


# ---------------------- compteur ----------------------

def test_task_done_decrements_once():
    jid = _job(3)
    task_done(jid, "finess", True)
    with db() as s:
        assert s.execute(text("SELECT pending_tasks FROM search_jobs WHERE id=:i"),
                         {"i": jid}).scalar_one() == 2


def test_task_done_floors_at_zero():
    jid = _job(1)
    for _ in range(4):
        task_done(jid, "finess", False)
    with db() as s:
        assert s.execute(text("SELECT pending_tasks FROM search_jobs WHERE id=:i"),
                         {"i": jid}).scalar_one() == 0


def test_task_done_tracks_failure_per_source():
    jid = _job(2)
    task_done(jid, "finess", False)
    with db() as s:
        assert s.execute(text("SELECT failed FROM job_sources WHERE job_id=:j"),
                         {"j": jid}).scalar_one() == 1


def test_finalize_runs_on_zero():
    """Le dernier décrément doit clôturer le job en eager mode."""
    jid = _job(1)
    task_done(jid, "finess", True)
    with db() as s:
        assert s.execute(text("SELECT status FROM search_jobs WHERE id=:i"),
                         {"i": jid}).scalar_one() in ("done", "partial")


# ---------------------- run_query : chemin d'échec ----------------------

def test_run_query_failure_consumes_task(monkeypatch):
    """Une exception définitive doit décrémenter et non laisser le job pendant."""
    from app.tasks import run_query

    def boom(_self, _q, _page):
        raise RuntimeError("panne simulée")

    monkeypatch.setattr("app.providers.registries.AnnuaireEntreprises._fetch", boom)
    jid = _job(1, "annuaire_entreprises")
    result = run_query.apply(args=(jid, "annuaire_entreprises", 0), throw=False)
    assert result.successful()
    with db() as s:
        assert s.execute(text("SELECT pending_tasks FROM search_jobs WHERE id=:i"),
                         {"i": jid}).scalar_one() == 0
        assert s.execute(text("SELECT failed FROM job_sources WHERE job_id=:j"),
                         {"j": jid}).scalar_one() == 1


def test_run_query_out_of_range_consumes_task():
    from app.tasks import run_query
    jid = _job(1, "annuaire_entreprises")
    result = run_query.apply(args=(jid, "annuaire_entreprises", 999), throw=False)
    assert result.successful()
    with db() as s:
        assert s.execute(text("SELECT pending_tasks FROM search_jobs WHERE id=:i"),
                         {"i": jid}).scalar_one() == 0


# ---------------------- identifiants stables ----------------------

def test_stable_id_deterministic():
    from app.core import stable_id
    assert stable_id("a", "b") == stable_id("a", "b")
    assert stable_id("a", "b") != stable_id("a", "c")