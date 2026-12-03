"""Sources registres et open data officielles."""
import base64
import json
import time

from app.core import conn, settings, stable_id
from app.domain import Listing, Query
from app.providers import AuthError, BaseProvider, ods_escape, ods_location

TOKEN_URL = "https://portail-api.insee.fr/token"
SIRENE_API = "https://api.insee.fr/entreprises/sirene/V3.11/siret"
DINUM_API = "https://recherche-entreprises.api.gouv.fr/search"
BODACC_API = "https://bodacc-datadila.opendatasoft.com/api/explore/v2.1/catalog/datasets/annonces-commerciales/records"
DECP_API = "https://data.economie.gouv.fr/api/explore/v2.1/catalog/datasets/decp-v3-marches-valides/records"
FINESS_API = "https://public.opendatasoft.com/api/explore/v2.1/catalog/datasets/etablissements-sanitaires-et-sociaux-finess/records"
OVERPASS_API = "https://overpass-api.de/api/interpreter"
WIKIDATA_API = "https://query.wikidata.org/sparql"
GLEIF_API = "https://api.gleif.org/api/v1/lei-records"
OPENCORP_API = "https://api.opencorporates.com/v0.4/companies/search"
CH_API = "https://api.company-information.service.gov.uk/search/companies"
CVR_API = "https://cvrapi.dk/api"
BRREG_API = "https://data.brreg.no/enhetsregisteret/api/enheter"
VIES_API = "https://ec.europa.eu/taxation_customs/vies/rest-api/ms/{ms}/vat/{vat}"


class Sirene(BaseProvider):
    slug = "insee_sirene"
    page_size = 100

    def _token(self) -> str:
        cached = conn().get("insee:token")
        if cached:
            return cached
        s = settings()
        if not s.insee_client_id:
            raise AuthError("identifiants INSEE absents")
        resp = self.http_post(
            TOKEN_URL,
            data={"grant_type": "client_credentials"},
            headers={"Authorization": f"Basic {s.insee_client_id}:{s.insee_client_secret}"},
        )
        data = self.check(resp)
        conn().setex("insee:token", int(data.get("expires_in", 3600)) - 60, data["access_token"])
        return data["access_token"]

    def _build_query(self, q: Query) -> str | None:
        parts: list[str] = []
        if q.naf_codes:
            parts.append(f"activitePrincipaleEtablissement:{q.naf_codes[0]}")
        if q.postal_code:
            parts.append(f"codePostalEtablissement:{q.postal_code}*")
        elif q.dept:
            parts.append(f"codePostalEtablissement:{q.dept}*")
        if q.keyword:
            parts.append(f"denominationUniteLegale:{q.keyword}*")
        return " AND ".join(parts) or None

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        built = self._build_query(q)
        if not built:
            return []
        data = self.check(self.http_get(
            SIRENE_API,
            params={"q": built, "nombre": self.page_size, "debut": (page - 1) * self.page_size},
            headers={"Authorization": f"Bearer {self._token()}"},
            auth="insee", cache=False,
        ))
        out = []
        for e in data.get("etablissements", []):
            adr = e.get("adresseEtablissement") or {}
            ul = e.get("uniteLegale") or {}
            out.append(Listing(
                external_id=e["siret"],
                name=ul.get("denominationUniteLegale") or ul.get("nomUniteLegale"),
                legal_name=ul.get("denominationUniteLegale"),
                siret=e["siret"], siren=e["siret"][:9],
                naf_code=e.get("activitePrincipaleEtablissement"),
                legal_form=ul.get("categorieJuridiqueUniteLegale"),
                street=f"{adr.get('numeroVoieEtablissement','')} {adr.get('libelleVoieEtablissement','')}".strip(),
                postal_code=adr.get("codePostalEtablissement"),
                city=adr.get("libelleCommuneEtablissement"),
                insee_code=adr.get("codeCommuneEtablissement"),
                channel="api", payload=e,
            ))
        return out


class AnnuaireEntreprises(BaseProvider):
    slug = "annuaire_entreprises"
    page_size = 25

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        params = {"q": q.keyword or "entreprise", "page": page, "per_page": self.page_size}
        if q.postal_code:
            params["code_postal"] = q.postal_code
        elif q.dept:
            params["departement"] = q.dept
        elif q.region:
            params["region"] = q.region
        if q.naf_codes:
            params["activite_principale"] = ",".join(q.naf_codes[:20])
        data = self.check(self.http_get(DINUM_API, params=params))
        out = []
        for r in data.get("results", []):
            siege = r.get("siege") or {}
            tranche = r.get("tranche_effectif_salarie")
            if isinstance(tranche, dict):
                employee_count = tranche.get("de")
            elif isinstance(tranche, int):
                employee_count = tranche
            else:
                employee_count = None
            out.append(Listing(
                external_id=r.get("siren") or str(r.get("nom_complet")),
                name=r.get("nom_complet"),
                legal_name=r.get("nom_raison_sociale"),
                siret=siege.get("siret"), siren=r.get("siren"),
                naf_code=r.get("activite_principale"),
                legal_form=r.get("nature_juridique"),
                employee_count=employee_count,
                street=siege.get("adresse"), postal_code=siege.get("code_postal"),
                city=siege.get("libelle_commune"), insee_code=siege.get("code_commune"),
                lat=siege.get("latitude"), lon=siege.get("longitude"),
                website=r.get("site_web"), created_at=r.get("date_creation"),
                channel="api", payload=r,
            ))
        return out


class Bodacc(BaseProvider):
    slug = "bodacc"
    page_size = 100

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        params = {"limit": self.page_size, "offset": (page - 1) * self.page_size,
                  "order_by": "dateparution desc"}
        where = []
        loc = ods_location(q.postal_code, q.dept, "cp", "cp")
        if loc:
            where.append(loc)
        if q.keyword:
            where.append(f"commercant LIKE '{ods_escape(q.keyword)}%'")
        if where:
            params["where"] = " AND ".join(where)
        data = self.check(self.http_get(BODACC_API, params=params))
        return [
            Listing(
                external_id=f"bodacc:{r.get('id') or r.get('registre')}",
                name=r.get("commercant"), siren=r.get("registre"),
                street=r.get("adresse"), postal_code=r.get("cp"), city=r.get("ville"),
                created_at=r.get("dateparution"), channel="api", payload=r,
            )
            for r in data.get("results", [])
        ]


class Decp(BaseProvider):
    slug = "decp"
    page_size = 100

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        params = {"limit": self.page_size, "offset": (page - 1) * self.page_size}
        where = []
        loc = ods_location(q.postal_code, q.dept, "code_departement", "code_departement")
        if loc:
            where.append(loc)
        if q.naf_codes:
            where.append(f"code_naf = '{ods_escape(q.naf_codes[0])}'")
        if where:
            params["where"] = " AND ".join(where)
        data = self.check(self.http_get(DECP_API, params=params))
        return [
            Listing(
                external_id=f"decp:{r.get('uid') or stable_id(r.get('titulaire_id', ''), r.get('date_notification', ''))}",
                name=r.get("titulaire_denomination_sociale"), siret=r.get("titulaire_id"),
                naf_code=r.get("code_naf"), city=r.get("lieu_execution"),
                dept_code=r.get("code_departement"), created_at=r.get("date_notification"),
                channel="api", payload=r,
            )
            for r in data.get("results", [])
        ]


class Finess(BaseProvider):
    slug = "finess"
    page_size = 100

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        params = {"limit": self.page_size, "offset": (page - 1) * self.page_size}
        loc = ods_location(q.postal_code, q.dept, "code_postal", "departement")
        if loc:
            params["where"] = loc
        data = self.check(self.http_get(FINESS_API, params=params))
        out = []
        for r in data.get("results", []):
            phone = r.get("telephone") or r.get("tel")
            if not phone:
                continue
            out.append(Listing(
                external_id=f"finess:{r.get('nofiness')}",
                name=r.get("raisonsociale") or r.get("nom"), phone_raw=phone,
                street=r.get("adresse"), postal_code=r.get("codepostal"),
                city=r.get("libellecommune"), channel="finess", payload=r,
            ))
        return out


class Overpass(BaseProvider):
    slug = "overpass"
    page_size = 500

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        if not (q.lat and q.lon):
            return []
        d = q.radius_m / 111_000
        bbox = f"({q.lat - d},{q.lon - d},{q.lat + d},{q.lon + d})"
        query = f'[out:json][timeout:60];(nwr["phone"]{bbox};nwr["contact:phone"]{bbox};);out center tags {self.page_size};'
        data = self.check(self.http_post(OVERPASS_API, data={"data": query}))
        out = []
        for e in data.get("elements", []):
            tags = e.get("tags", {})
            phone = tags.get("phone") or tags.get("contact:phone")
            if not phone:
                continue
            center = e.get("center") or e
            out.append(Listing(
                external_id=f"osm:{e['type']}/{e['id']}",
                name=tags.get("name"), phone_raw=phone,
                street=f"{tags.get('addr:housenumber','')} {tags.get('addr:street','')}".strip() or None,
                postal_code=tags.get("addr:postcode"), city=tags.get("addr:city"),
                lat=center.get("lat"), lon=center.get("lon"),
                website=tags.get("website"), channel="osm", payload={"tags": tags},
            ))
        return out


WIKIDATA_TPL = """SELECT ?item ?itemLabel ?phone ?street ?cp ?city WHERE {{
  VALUES ?country {{ wd:Q142 wd:Q31 wd:Q183 wd:Q38 wd:Q39 wd:Q55 wd:Q29 }}
  ?item wdt:P17 ?country ; wdt:P1329 ?phone .
  OPTIONAL {{ ?item wdt:P131 ?cityItem . ?cityItem rdfs:label ?city FILTER(lang(?city)="fr") }}
  OPTIONAL {{ ?item wdt:P6375 ?street }}
  OPTIONAL {{ ?item wdt:P281 ?cp }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "fr,en". }}
}} LIMIT {n} OFFSET {o}"""


class Wikidata(BaseProvider):
    slug = "wikidata"
    page_size = 200

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        data = self.check(self.http_get(
            WIKIDATA_API,
            params={"query": WIKIDATA_TPL.format(n=self.page_size, o=(page - 1) * self.page_size),
                    "format": "json"},
            headers={"Accept": "application/sparql-results+json"}, cache=False,
        ))
        out = []
        for b in data.get("results", {}).get("bindings", []):
            out.append(Listing(
                external_id=f"wd:{b['item']['value'].rsplit('/', 1)[-1]}",
                name=b.get("itemLabel", {}).get("value"), phone_raw=b["phone"]["value"],
                street=b.get("street", {}).get("value"), postal_code=b.get("cp", {}).get("value"),
                city=b.get("city", {}).get("value"), channel="api", payload=b,
            ))
        return out


class Gleif(BaseProvider):
    slug = "gleif_lei"
    page_size = 100

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        params = {"page[size]": self.page_size, "page[number]": page}
        if q.region:
            params["filter[entity.legalAddress.country]"] = q.region
        data = self.check(self.http_get(GLEIF_API, params=params))
        out = []
        for r in data.get("data", []):
            ent = r["attributes"]["entity"]
            adr = ent.get("legalAddress") or {}
            out.append(Listing(
                external_id=r["id"],
                name=(ent.get("legalName") or {}).get("name"),
                street=" ".join(filter(None, [(adr.get("addressLines") or [None])[0], adr.get("street")])),
                postal_code=adr.get("postalCode"), city=adr.get("city"),
                country_code=adr.get("country") or "FR", channel="api", payload=r,
            ))
        return out


class OpenCorporates(BaseProvider):
    slug = "opencorporates"
    page_size = 30

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        key = settings().opencorporates_key
        if not key:
            raise AuthError("clé OpenCorporates absente")
        params = {"q": q.keyword or "entreprise", "per_page": self.page_size,
                  "page": page, "api_token": key}
        if q.region:
            params["jurisdiction_code"] = q.region.lower()
        data = self.check(self.http_get(OPENCORP_API, params=params, auth="oc"))
        out = []
        for c in data.get("results", {}).get("companies", []):
            co = c.get("company", {})
            adr = co.get("registered_address") or {}
            out.append(Listing(
                external_id=co.get("company_number") or co.get("name"),
                name=co.get("name"), street=adr.get("street_address"),
                postal_code=adr.get("postal_code"), city=adr.get("locality"),
                country_code=(adr.get("country_code") or "FR")[:2], channel="api", payload=co,
            ))
        return out


class CompaniesHouse(BaseProvider):
    slug = "companies_house"
    page_size = 20

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        key = settings().companies_house_key
        if not key:
            raise AuthError("clé Companies House absente")
        auth = base64.b64encode(f"{key}:".encode()).decode()
        data = self.check(self.http_get(
            CH_API,
            params={"q": q.keyword or "company", "items_per_page": self.page_size,
                    "start_index": (page - 1) * self.page_size + 1},
            headers={"Authorization": f"Basic {auth}"}, auth="ch", cache=False,
        ))
        return [
            Listing(
                external_id=r["company_number"], name=r.get("title"),
                street=(r.get("address_snippet") or "").split(",")[0],
                country_code="GB", channel="api", payload=r,
            )
            for r in data.get("items", [])
        ]


class Cvr(BaseProvider):
    slug = "cvr_dk"
    page_size = 1

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        if not q.keyword:
            return []
        try:
            data = self.check(self.http_get(CVR_API, params={"search": q.keyword, "country": "dk"}))
        except Exception:
            return []
        if not data.get("vat"):
            return []
        return [Listing(
            external_id=str(data["vat"]), name=data.get("name"), phone_raw=data.get("phone"),
            street=data.get("address"), postal_code=str(data.get("zipcode") or ""),
            city=data.get("city"), country_code="DK", channel="api", payload=data,
        )]


class Brreg(BaseProvider):
    slug = "brreg_no"
    page_size = 100

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        params = {"size": self.page_size, "page": page - 1}
        if q.keyword:
            params["navn"] = q.keyword
        data = self.check(self.http_get(BRREG_API, params=params))
        out = []
        for e in data.get("_embedded", {}).get("enheter", []):
            adr = e.get("forretningsadresse") or {}
            out.append(Listing(
                external_id=e["organisasjonsnummer"], name=e.get("navn"),
                street=" ".join(adr.get("adresse") or []),
                postal_code=adr.get("postnummer"), city=adr.get("poststed"),
                country_code="NO", channel="api", payload=e,
            ))
        return out


class Vies(BaseProvider):
    slug = "vies_eu"
    page_size = 20

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        if not q.vat:
            return []
        try:
            data = self.check(self.http_get(VIES_API.format(ms=q.vat[:2], vat=q.vat[2:]), cache=False))
        except Exception:
            return []
        if not data.get("isValid"):
            return []
        addr = (data.get("address") or "").splitlines()
        return [Listing(
            external_id=f"vies:{q.vat}", name=data.get("name"),
            street=addr[0] if addr else None,
            city=addr[-1] if len(addr) > 1 else None,
            country_code=q.vat[:2], channel="api", payload=data,
        )]


CLASSES = {
    "insee_sirene": Sirene, "annuaire_entreprises": AnnuaireEntreprises,
    "bodacc": Bodacc, "decp": Decp, "finess": Finess, "overpass": Overpass,
    "wikidata": Wikidata, "gleif_lei": Gleif, "opencorporates": OpenCorporates,
    "companies_house": CompaniesHouse, "cvr_dk": Cvr, "brreg_no": Brreg, "vies_eu": Vies,
}