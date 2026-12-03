"""Sources annuaires à clé, PagesJaunes, et validation Twilio."""
import base64
import re

from app.core import settings, stable_id
from app.domain import Listing, Query
from app.providers import AuthError, BaseProvider

FSQ_API = "https://api.foursquare.com/v3/places/search"
TOMTOM_API = "https://api.tomtom.com/search/2/search/{q}.json"
BING_API = "https://dev.virtualearth.net/REST/v1/LocalSearch/"
PAPPERS_API = "https://api.pappers.fr/v2/recherche"
GPLACES_API = "https://places.googleapis.com/v1/places:searchText"
GPLACES_FIELDS = ("places.id,places.displayName,places.internationalPhoneNumber,"
                  "places.formattedAddress,places.websiteUri")
TWILIO_API = "https://lookups.twilio.com/v2/PhoneNumbers/{e}"
PJ_PHONE = re.compile(r'"phoneNumber"\s*:\s*"([^"]+)"')
PJ_NAME = re.compile(r'"name"\s*:\s*"([^"]+)"')


class Foursquare(BaseProvider):
    slug = "foursquare"
    page_size = 50

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        key = settings().foursquare_key
        if not key:
            raise AuthError("clé Foursquare absente")
        params = {"query": q.keyword or "entreprise", "limit": self.page_size,
                  "fields": "fsq_id,name,tel,location,geocodes"}
        if q.lat and q.lon:
            params.update({"ll": f"{q.lat},{q.lon}", "radius": min(q.radius_m, 100000)})
        elif q.city:
            params["near"] = q.city
        data = self.check(self.http_get(FSQ_API, params=params, headers={"Authorization": key}, auth="fsq"))
        out = []
        for p in data.get("results", []):
            if not p.get("tel"):
                continue
            loc = p.get("location") or {}
            geo = (p.get("geocodes") or {}).get("main") or {}
            out.append(Listing(
                external_id=p["fsq_id"], name=p.get("name"), phone_raw=p["tel"],
                street=loc.get("address"), postal_code=loc.get("postcode"), city=loc.get("locality"),
                lat=geo.get("latitude"), lon=geo.get("longitude"), channel="api", payload=p,
            ))
        return out


class TomTom(BaseProvider):
    slug = "tomtom"
    page_size = 20

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        key = settings().tomtom_key
        if not key:
            raise AuthError("clé TomTom absente")
        params = {"key": key, "limit": self.page_size, "ofs": (page - 1) * self.page_size,
                  "countrySet": "FR", "language": "fr-FR"}
        term = q.keyword or "entreprise"
        if q.lat and q.lon:
            params.update({"lat": q.lat, "lon": q.lon, "radius": min(q.radius_m, 50000)})
        elif q.city:
            term = f"{term} {q.city}"
        data = self.check(self.http_get(TOMTOM_API.format(q=term), params=params, auth="tt"))
        out = []
        for r in data.get("results", []):
            phone = (r.get("poi") or {}).get("phone")
            if not phone:
                continue
            addr = r.get("address") or {}
            out.append(Listing(
                external_id=r["id"], name=(r.get("poi") or {}).get("name"), phone_raw=phone,
                street=f"{addr.get('streetNumber','')} {addr.get('streetName','')}".strip(),
                postal_code=addr.get("postalCode"), city=addr.get("municipality"),
                lat=(r.get("position") or {}).get("lat"), lon=(r.get("position") or {}).get("lon"),
                channel="api", payload=r,
            ))
        return out


class BingMaps(BaseProvider):
    slug = "bing_maps"
    page_size = 20

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        key = settings().bing_maps_key
        if not key:
            raise AuthError("clé Bing Maps absente")
        params = {"q": q.keyword or "entreprise", "maxResults": self.page_size,
                  "key": key, "culture": "fr-FR"}
        if q.lat and q.lon:
            params.update({"userLocation": f"{q.lat},{q.lon}", "radius": q.radius_m / 1000})
        elif q.city:
            params["q"] = f"{q.keyword or ''} {q.city}".strip()
        data = self.check(self.http_get(BING_API, params=params, auth="bing"))
        out = []
        for s in data.get("resourceSets", [{}])[0].get("resources", []):
            if not s.get("PhoneNumber"):
                continue
            coords = (s.get("point") or {}).get("coordinates") or [None, None]
            out.append(Listing(
                external_id=f"bing:{stable_id(str(s.get('EntityID') or s.get('Name')))}",
                name=s.get("Name"), phone_raw=s["PhoneNumber"],
                street=(s.get("Address") or {}).get("addressLine"),
                postal_code=(s.get("Address") or {}).get("postalCode"),
                city=(s.get("Address") or {}).get("locality"),
                lat=coords[0], lon=coords[1], channel="api", payload=s,
            ))
        return out


class Pappers(BaseProvider):
    slug = "pappers"
    page_size = 20

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        key = settings().pappers_key
        if not key:
            raise AuthError("clé Pappers absente")
        params = {"api_token": key, "q": q.keyword or "entreprise", "page": page}
        if q.postal_code:
            params["code_postal"] = q.postal_code
        elif q.dept:
            params["departement"] = q.dept
        if q.naf_codes:
            params["code_naf"] = q.naf_codes[0]
        data = self.check(self.http_get(PAPPERS_API, params=params, auth="pp"))
        return [
            Listing(
                external_id=f"pappers:{r.get('siren')}", name=r.get("nom_entreprise"),
                siret=r.get("siret"), siren=r.get("siren"), naf_code=r.get("code_naf"),
                street=(r.get("siege") or {}).get("adresse_ligne_1"),
                postal_code=(r.get("siege") or {}).get("code_postal"),
                city=(r.get("siege") or {}).get("ville"), phone_raw=r.get("telephone"),
                channel="api", payload=r,
            )
            for r in data.get("resultats", [])
        ]


class GooglePlaces(BaseProvider):
    slug = "google_places"
    page_size = 20

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        key = settings().google_places_key
        if not key:
            raise AuthError("clé Google Places absente")
        body = {"textQuery": f"{q.keyword or ''} {q.where}".strip(), "languageCode": "fr", "pageSize": 20}
        data = self.check(self.http_post(
            GPLACES_API, json=body,
            headers={"X-Goog-Api-Key": key, "X-Goog-FieldMask": GPLACES_FIELDS},
        ))
        out = []
        for p in data.get("places", []):
            if not p.get("internationalPhoneNumber"):
                continue
            out.append(Listing(
                external_id=p["id"], name=(p.get("displayName") or {}).get("text"),
                phone_raw=p["internationalPhoneNumber"], street=p.get("formattedAddress"),
                website=p.get("websiteUri"), channel="api", payload=p,
            ))
        return out


class PagesJaunes(BaseProvider):
    slug = "pagesjaunes"
    page_size = 15

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        url = (f"https://www.pagesjaunes.fr/annuaire/"
               f"chercher-les-plus-rechercher-par-activite/{'-'.join((q.keyword or '').split())}/{q.where}")
        resp = self.http_get(url, params={"page": page}, cache=False,
                             check_robots=False, use_proxy=True)
        if resp.status_code != 200:
            return []
        phones = PJ_PHONE.findall(resp.text)
        names = PJ_NAME.findall(resp.text)
        return [
            Listing(
                external_id=f"pj:{stable_id(ph)}",
                name=names[i] if i < len(names) else None,
                phone_raw=ph.replace(" ", ""), channel="regex", payload={},
            )
            for i, ph in enumerate(phones)
        ]


class PhoneLookup(BaseProvider):
    """Source de validation : `search()` ne renvoie rien, `lookup()` interroge Twilio."""

    slug = "phone_lookup"
    page_size = 1

    def _fetch(self, q: Query, page: int) -> list[Listing]:
        return []

    def lookup(self, e164: str) -> dict:
        sid = settings().twilio_sid
        token = settings().twilio_token
        if not sid or not token:
            raise AuthError("identifiants Twilio absents")
        auth_header = base64.b64encode(f"{sid}:{token}".encode()).decode()
        resp = self.http_get(
            TWILIO_API.format(e=e164),
            params={"Fields": "line_type_intelligence"},
            headers={"Authorization": f"Basic {auth_header}"},
            auth="twilio", cache=False,
        )
        data = self.check(resp)
        intel = data.get("line_type_intelligence") or {}
        return {
            "valid": bool(data.get("valid")),
            "type": (intel.get("type") or "unknown").lower(),
            "carrier": intel.get("carrier_name"),
        }


CLASSES = {
    "foursquare": Foursquare, "tomtom": TomTom, "bing_maps": BingMaps,
    "pappers": Pappers, "google_places": GooglePlaces, "pagesjaunes": PagesJaunes,
    "phone_lookup": PhoneLookup,
}