from __future__ import annotations

from functools import lru_cache
import logging
import math
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple

import countrystatecity_countries as csc
import pgeocode
import requests
import zipcodes

logger = logging.getLogger("app.services.locations")

_COUNTRY_ALIASES: Dict[str, str] = {
    "uk": "GB",
    "u.k.": "GB",
    "great britain": "GB",
    "britain": "GB",
    "england": "GB",
    "united kingdom": "GB",
    "us": "US",
    "u.s.": "US",
    "u.s.a.": "US",
    "usa": "US",
    "united states": "US",
    "united states of america": "US",
    "uae": "AE",
    "u.a.e.": "AE",
    "united arab emirates": "AE",
    "russia": "RU",
    "south korea": "KR",
    "north korea": "KP",
    "vietnam": "VN",
}

_US_ZIP_RE = re.compile(r"^\d{5}(?:-\d{4})?$")
_IN_PIN_RE = re.compile(r"^[1-9]\d{5}$")
_UK_POSTCODE_RE = re.compile(r"^([A-Z]{1,2}\d[A-Z\d]?)\s*(\d[A-Z]{2})?$", re.IGNORECASE)
_CA_POSTCODE_RE = re.compile(
    r"^([ABCEGHJ-NPRSTVXY]\d[ABCEGHJ-NPRSTV-Z])(?:\s?(\d[ABCEGHJ-NPRSTV-Z]\d))?$",
    re.IGNORECASE,
)
_FOUR_DIGIT_RE = re.compile(r"^\d{4}$")


def _clean_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "null"}:
        return None
    return text


@lru_cache(maxsize=1)
def _cached_countries() -> Tuple[csc.Country, ...]:
    return tuple(sorted(csc.get_countries(), key=lambda c: c.name.lower()))


@lru_cache(maxsize=1)
def _country_lookup_maps() -> Tuple[Dict[str, csc.Country], Dict[str, csc.Country], Dict[str, csc.Country]]:
    by_iso2: Dict[str, csc.Country] = {}
    by_iso3: Dict[str, csc.Country] = {}
    by_name: Dict[str, csc.Country] = {}
    for item in _cached_countries():
        by_iso2[item.iso2.upper()] = item
        by_iso3[item.iso3.upper()] = item
        by_name[item.name.strip().lower()] = item
    return by_iso2, by_iso3, by_name


def resolve_country(query: Optional[str]) -> Optional[csc.Country]:
    raw = _clean_str(query)
    if not raw:
        return None
    by_iso2, by_iso3, by_name = _country_lookup_maps()
    upper = raw.upper()
    lower = raw.lower()
    if upper in by_iso2:
        return by_iso2[upper]
    if upper in by_iso3:
        return by_iso3[upper]
    if lower in _COUNTRY_ALIASES:
        return by_iso2.get(_COUNTRY_ALIASES[lower])
    if lower in by_name:
        return by_name[lower]
    for item in _cached_countries():
        if lower in item.name.lower():
            return item
    return None


@lru_cache(maxsize=260)
def _cached_states(country_iso2: str) -> Tuple[csc.State, ...]:
    return tuple(
        sorted(csc.get_states_of_country(country_iso2.upper()), key=lambda s: s.name.lower())
    )


def resolve_state(country_iso2: str, state_query: Optional[str]) -> Optional[csc.State]:
    raw = _clean_str(state_query)
    if not raw:
        return None
    states = _cached_states(country_iso2)
    upper = raw.upper()
    lower = raw.lower()

    for st in states:
        if st.state_code.upper() == upper or st.name.strip().lower() == lower:
            return st

    # Strip prefixes like "Land Berlin" -> "Berlin" or "State of ..."
    stripped = re.sub(r"^(land|state of|province of)\s+", "", lower).strip()
    for st in states:
        if st.name.strip().lower() == stripped:
            return st

    for st in states:
        st_lower = st.name.strip().lower()
        if lower in st_lower or st_lower in lower:
            return st
    return None


@lru_cache(maxsize=1024)
def _cached_cities_for_state(country_iso2: str, state_code: str) -> Tuple[str, ...]:
    raw = csc.get_cities_of_state(country_iso2.upper(), state_code)
    seen = set()
    names: List[str] = []
    for city in raw:
        name = _clean_str(city.name)
        if name and name.lower() not in seen:
            seen.add(name.lower())
            names.append(name)
    return tuple(sorted(names, key=lambda n: n.lower()))


@lru_cache(maxsize=260)
def _cached_cities_for_country(country_iso2: str) -> Tuple[str, ...]:
    raw = csc.get_cities_of_country(country_iso2.upper())
    seen = set()
    names: List[str] = []
    for city in raw:
        name = _clean_str(city.name)
        if name and name.lower() not in seen:
            seen.add(name.lower())
            names.append(name)
    return tuple(sorted(names, key=lambda n: n.lower()))


def _normalize_city_candidate(
    country_iso2: str,
    state_code: Optional[str],
    candidates: List[Optional[str]],
) -> Optional[str]:
    clean_candidates: List[str] = []
    for cand in candidates:
        c = _clean_str(cand)
        if not c:
            continue
        if "," in c:
            for part in c.split(","):
                p = _clean_str(part)
                if p:
                    clean_candidates.append(p)
        else:
            clean_candidates.append(c)

    if not clean_candidates:
        return None

    known_cities = (
        _cached_cities_for_state(country_iso2, state_code)
        if state_code
        else _cached_cities_for_country(country_iso2)
    )
    city_map = {name.lower(): name for name in known_cities}

    def _variants(term: str) -> List[str]:
        out = [term]
        cleaned = re.sub(r"\s*\([^)]*\)", "", term).strip()
        if cleaned and cleaned != term:
            out.append(cleaned)
        for suffix in (" city", " district", " town", " h.o", " s.o", " g.p.o.", " g.p.o"):
            if cleaned.lower().endswith(suffix):
                trimmed = cleaned[: -len(suffix)].strip()
                if trimmed:
                    out.append(trimmed)
        return out

    # 1. Prefer exact match in canonical state city list
    for raw_term in clean_candidates:
        for variant in _variants(raw_term):
            matched = city_map.get(variant.lower())
            if matched:
                return matched

    # 2. Substring match on longer tokens
    for raw_term in clean_candidates:
        for variant in _variants(raw_term):
            v_low = variant.lower()
            if len(v_low) < 4:
                continue
            for c_low, canonical in city_map.items():
                if v_low == c_low or (len(c_low) >= 4 and (v_low in c_low or c_low in v_low)):
                    return canonical

    # 3. Clean fallback
    for raw_term in clean_candidates:
        for variant in _variants(raw_term):
            if variant:
                return variant
    return clean_candidates[0]


def _pgeocode_cache_exists(iso2: str) -> bool:
    data_dir = Path.home() / "pgeocode_data"
    return (data_dir / f"{iso2.upper()}.txt").is_file()


@lru_cache(maxsize=32)
def _get_nominatim(iso2: str) -> pgeocode.Nominatim:
    return pgeocode.Nominatim(iso2.upper())


class LocationService:
    """Reference location lookups backed by countrystatecity-countries, pgeocode, and zipcodes."""

    @classmethod
    def list_countries(cls) -> List[Dict[str, str]]:
        return [
            {
                "name": c.name,
                "iso2": c.iso2,
                "iso3": c.iso3,
            }
            for c in _cached_countries()
        ]

    @classmethod
    def list_states(cls, country: str) -> Dict[str, Any]:
        country_obj = resolve_country(country)
        if country_obj is None:
            return {"country": None, "iso2": None, "items": []}
        states = _cached_states(country_obj.iso2)
        return {
            "country": country_obj.name,
            "iso2": country_obj.iso2,
            "items": [{"name": st.name, "iso2": st.state_code} for st in states],
        }

    @classmethod
    def list_cities(cls, country: str, state: Optional[str] = None) -> Dict[str, Any]:
        country_obj = resolve_country(country)
        if country_obj is None:
            return {"country": None, "state": None, "items": []}

        state_obj = resolve_state(country_obj.iso2, state) if state else None
        if state_obj is not None:
            names = _cached_cities_for_state(country_obj.iso2, state_obj.state_code)
            if not names and not _cached_states(country_obj.iso2):
                names = _cached_cities_for_country(country_obj.iso2)
        elif not state or not _clean_str(state):
            names = _cached_cities_for_country(country_obj.iso2)
        else:
            # State string not found in canonical subdivisions; return country-level fallback
            names = _cached_cities_for_country(country_obj.iso2)

        return {
            "country": country_obj.name,
            "state": state_obj.name if state_obj else _clean_str(state),
            "items": [{"name": name} for name in names],
        }

    @classmethod
    def _lookup_us_zipcodes(cls, code: str) -> Optional[Dict[str, Any]]:
        zip5 = code.split("-")[0].strip()
        if not zip5.isdigit() or len(zip5) != 5:
            return None
        try:
            matches = zipcodes.matching(zip5)
        except Exception:
            matches = []
        if not matches:
            return None
        hit = matches[0]
        country_obj = resolve_country("US")
        state_obj = resolve_state("US", hit.get("state")) if country_obj else None
        city_name = _normalize_city_candidate(
            "US",
            state_obj.state_code if state_obj else None,
            [hit.get("city"), *(hit.get("acceptable_cities") or [])],
        )
        return {
            "found": True,
            "pincode": zip5,
            "country": country_obj.name if country_obj else "United States",
            "country_iso2": "US",
            "state": state_obj.name if state_obj else hit.get("state"),
            "state_iso2": state_obj.state_code if state_obj else hit.get("state"),
            "city": city_name or hit.get("city"),
            "source": "zipcodes",
        }

    @classmethod
    def _lookup_zippopotam(cls, iso2: str, code: str) -> Optional[Dict[str, Any]]:
        query_code = code.strip()
        if iso2.upper() == "GB":
            m = _UK_POSTCODE_RE.match(query_code)
            if not m:
                return None
            query_code = m.group(1).upper()
        elif iso2.upper() == "CA":
            m = _CA_POSTCODE_RE.match(query_code)
            if not m:
                return None
            query_code = m.group(1).upper()

        try:
            res = requests.get(
                f"https://api.zippopotam.us/{iso2.lower()}/{query_code}",
                timeout=2.5,
                headers={"User-Agent": "SiteSense/1.0"},
            )
            if res.status_code != 200:
                return None
            data = res.json()
        except Exception:
            return None

        places = data.get("places") or []
        if not places:
            return None
        place = places[0]
        country_obj = resolve_country(iso2)
        canonical_iso2 = country_obj.iso2 if country_obj else iso2.upper()
        raw_state = _clean_str(place.get("state"))
        raw_place = _clean_str(place.get("place name"))
        state_obj = resolve_state(canonical_iso2, raw_state)
        if state_obj is None and canonical_iso2 == "GB" and raw_place:
            # In GB, countrystatecity includes subdivisions such as "London", "Manchester"
            state_obj = resolve_state("GB", raw_place)
        city_name = _normalize_city_candidate(
            canonical_iso2,
            state_obj.state_code if state_obj else None,
            [raw_place],
        )
        return {
            "found": True,
            "pincode": code.strip().upper() if iso2.upper() in ("GB", "CA") else code.strip(),
            "country": country_obj.name if country_obj else (data.get("country") or canonical_iso2),
            "country_iso2": canonical_iso2,
            "state": state_obj.name if state_obj else raw_state,
            "state_iso2": state_obj.state_code if state_obj else _clean_str(place.get("state abbreviation")),
            "city": city_name or raw_place,
            "source": "zippopotam",
        }

    @classmethod
    def _lookup_pgeocode(cls, iso2: str, code: str) -> Optional[Dict[str, Any]]:
        upper_iso2 = iso2.upper()
        # Avoid downloading massive multi-million-row GB dataset synchronously; use cached GB.txt if present or zippopotam fallback
        if upper_iso2 == "GB" and not _pgeocode_cache_exists("GB"):
            return None

        query_code = code.strip()
        if upper_iso2 == "CA":
            m = _CA_POSTCODE_RE.match(query_code)
            if not m:
                return None
            query_code = m.group(1).upper()
        elif upper_iso2 == "US":
            query_code = query_code.split("-")[0].strip()

        try:
            nom = _get_nominatim(upper_iso2)
            row = nom.query_postal_code(query_code)
        except Exception as exc:
            logger.debug("pgeocode lookup failed for %s/%s: %s", upper_iso2, query_code, exc)
            return None

        state_name = _clean_str(row.get("state_name"))
        county_name = _clean_str(row.get("county_name"))
        community_name = _clean_str(row.get("community_name"))
        place_name = _clean_str(row.get("place_name"))

        if not any((state_name, county_name, community_name, place_name)):
            return None

        country_obj = resolve_country(upper_iso2)
        canonical_iso2 = country_obj.iso2 if country_obj else upper_iso2
        state_obj = resolve_state(canonical_iso2, state_name) or resolve_state(
            canonical_iso2, _clean_str(row.get("state_code"))
        )
        city_name = _normalize_city_candidate(
            canonical_iso2,
            state_obj.state_code if state_obj else None,
            [county_name, community_name, place_name],
        )
        return {
            "found": True,
            "pincode": code.strip().upper() if upper_iso2 in ("GB", "CA") else code.strip(),
            "country": country_obj.name if country_obj else canonical_iso2,
            "country_iso2": canonical_iso2,
            "state": state_obj.name if state_obj else state_name,
            "state_iso2": state_obj.state_code if state_obj else _clean_str(row.get("state_code")),
            "city": city_name,
            "source": "pgeocode",
        }

    @classmethod
    def _candidate_countries_for_pincode(
        cls, pincode: str, country: Optional[str]
    ) -> List[str]:
        if country:
            c_obj = resolve_country(country)
            if c_obj is not None:
                return [c_obj.iso2]

        clean = pincode.strip()
        if _IN_PIN_RE.match(clean):
            return ["IN"]
        if _CA_POSTCODE_RE.match(clean):
            return ["CA"]
        if _UK_POSTCODE_RE.match(clean):
            return ["GB"]
        if _US_ZIP_RE.match(clean):
            return ["US", "DE", "FR", "IT", "ES"]
        if _FOUR_DIGIT_RE.match(clean):
            return ["AU", "CH", "NZ", "AT", "BE"]
        return []

    @classmethod
    def lookup_pincode(
        cls,
        pincode: str,
        country: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean = (pincode or "").strip()
        if len(clean) < 3:
            return {
                "found": False,
                "pincode": clean,
                "country": None,
                "country_iso2": None,
                "state": None,
                "state_iso2": None,
                "city": None,
                "source": None,
            }

        candidates = cls._candidate_countries_for_pincode(clean, country)
        for iso2 in candidates:
            if iso2 == "US":
                us_hit = cls._lookup_us_zipcodes(clean)
                if us_hit is not None:
                    return us_hit

            pg_hit = cls._lookup_pgeocode(iso2, clean)
            if pg_hit is not None:
                return pg_hit

            zp_hit = cls._lookup_zippopotam(iso2, clean)
            if zp_hit is not None:
                return zp_hit

        return {
            "found": False,
            "pincode": clean,
            "country": None,
            "country_iso2": None,
            "state": None,
            "state_iso2": None,
            "city": None,
            "source": None,
        }
