"""Nominatim lookup: address normalization + the bbox-gated geocode call."""

import logging
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass

import httpx

from app.constants.http import HEADER_USER_AGENT
from app.constants.ingestion import (
    CONTENT_FILTER_WHITESPACE_COLLAPSE_RE,
    ESTONIAN_STREET_TYPE_WORDS,
    GEOCODE_COUNTRY_SUFFIX,
    GEOCODE_COUNTY_RE,
    GEOCODE_FLOOR_RE,
    GEOCODE_INITIAL_RE,
    GEOCODE_LOCALITY_KEYS,
    GEOCODE_LOCALITY_WORD_RE,
    GEOCODE_SECONDARY_UNIT_RE,
    GEOCODE_TALLINN_RE,
    GEOCODE_UNIT_SUFFIX_RE,
    NOMINATIM_BASE_URL,
    NOMINATIM_QUERY_PARAMS,
    NOMINATIM_USER_AGENT,
)
from app.ingestion.adapter import coords_in_tallinn
from app.ingestion.http_client import http_get, read_json
from app.ingestion.patterns import alternation_pattern

log = logging.getLogger(__name__)

# Pre-compiled patterns built from constants - avoids re-compiling per call.
_STREET_TYPE_PATTERN = alternation_pattern(ESTONIAN_STREET_TYPE_WORDS)
_INITIAL_RE = re.compile(GEOCODE_INITIAL_RE)
_UNIT_SUFFIX_RE = re.compile(GEOCODE_UNIT_SUFFIX_RE, re.IGNORECASE)
_FLOOR_RE = re.compile(GEOCODE_FLOOR_RE, re.IGNORECASE)
_COUNTY_RE = re.compile(GEOCODE_COUNTY_RE, re.IGNORECASE)
_SECONDARY_UNIT_RE = re.compile(GEOCODE_SECONDARY_UNIT_RE, re.IGNORECASE)
_WHITESPACE_COLLAPSE_PATTERN = re.compile(CONTENT_FILTER_WHITESPACE_COLLAPSE_RE)
_TALLINN_RE = re.compile(GEOCODE_TALLINN_RE)


def normalize_address_for_geocoding(address: str) -> str:
    """Return a Nominatim-friendly version of a Fienta venue_address.

    Strips Estonian street-type words entirely (OSM stores streets by bare name,
    so the type word is what makes the match fail), drops a leading personal-name
    initial, unit suffixes, floor notes, and county markers, then appends
    ", Estonia" to anchor country matching. The whitespace-collapse cleans up the
    gaps left by stripping. The stored venue_address is never mutated — query-only.
    """
    result = address
    result = _INITIAL_RE.sub("", result)
    result = _FLOOR_RE.sub("", result)
    result = _COUNTY_RE.sub("", result)
    result = _SECONDARY_UNIT_RE.sub("", result)
    result = _UNIT_SUFFIX_RE.sub("", result)
    result = _STREET_TYPE_PATTERN.sub("", result)
    result = _WHITESPACE_COLLAPSE_PATTERN.sub(" ", result).strip().rstrip(",").strip()
    if not result.endswith(GEOCODE_COUNTRY_SUFFIX):
        result += GEOCODE_COUNTRY_SUFFIX
    return result


def _fold(text: str) -> str:
    """Case- and diacritic-insensitive form, so "Riga" matches Nominatim's "Rīga"."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def address_names_tallinn(address: str) -> bool:
    """Whether the address names Tallinn anywhere (also "Põhja-Tallinn")."""
    return _TALLINN_RE.search(address) is not None


def address_names_locality(address: str, localities: Iterable[str]) -> bool:
    """Whether ``address`` names one of ``localities`` after its street part.

    Corroborates an out-of-bbox Nominatim match (#721): "Vanemuise 6, Tartu"
    names the Tartu the match landed in, so the event is in Tartu. Only the
    comma-separated parts after the first count, so a bare place name ("Kopli",
    also a Saaremaa village) or a street named after a town ("Pärnu mnt 10", a
    Tallinn street) never confirms. An address that names Tallinn anywhere
    never confirms either. Case and diacritics are ignored.
    """
    if address_names_tallinn(address):
        return False
    parts = [_fold(part) for part in address.split(",")[1:]]
    for locality in localities:
        pattern = re.compile(
            GEOCODE_LOCALITY_WORD_RE.format(re.escape(_fold(locality)))
        )
        if any(pattern.search(part) for part in parts):
            return True
    return False


@dataclass(frozen=True)
class GeocodeHit:
    """A Nominatim match: its coords and the place names it lies in
    (``GEOCODE_LOCALITY_KEYS`` of its addressdetails, in that order)."""

    lat: float
    lng: float
    localities: tuple[str, ...] = ()


async def lookup_address(
    client: httpx.AsyncClient, address: str, original: str | None = None
) -> GeocodeHit | None:
    """Look up an address via Nominatim, returning its first match or None.

    ``address`` is the normalized query sent to Nominatim; ``original`` is the
    raw venue_address, used only in the no-match log line. No bbox gate: the
    caller decides what an out-of-bbox match means (see ``geocode_address``).
    """
    response = await http_get(
        client,
        NOMINATIM_BASE_URL,
        params={"q": address, **NOMINATIM_QUERY_PARAMS},
        headers={HEADER_USER_AGENT: NOMINATIM_USER_AGENT},
    )
    try:
        results = read_json(response)
        if not results:
            log.warning(
                "geocode no match: query=%r original=%r",
                address,
                original or address,
            )
            return None
        first = results[0]
        lat, lng = float(first["lat"]), float(first["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    details = first.get("address")
    localities = (
        tuple(
            name
            for key in GEOCODE_LOCALITY_KEYS
            if isinstance(name := details.get(key), str) and name
        )
        if isinstance(details, dict)
        else ()
    )
    return GeocodeHit(lat, lng, localities)


async def geocode_address(
    client: httpx.AsyncClient, address: str, original: str | None = None
) -> tuple[float, float] | None:
    """Look up an address via Nominatim, returning ``(lat, lng)`` or None if no match.

    ``address`` is the normalized query sent to Nominatim.
    ``original`` is the raw venue_address (used only in the log lines).

    A result outside ``TALLINN_REGION_BBOX`` is treated as no match (logged +
    discarded, not stored) — a bare district/place name can collide with an
    identically-named place elsewhere in Estonia (e.g. Tallinn's Kopli district
    vs. a Kopli village on Saaremaa), and the publish gate's own bbox backstop
    would reject the wrong coord anyway. Used for organizer Venues; the Event
    pass calls ``lookup_address`` itself so an out-of-bbox match the address
    corroborates can mark the event out of area (#721).
    """
    hit = await lookup_address(client, address, original)
    if hit is None:
        return None
    if not coords_in_tallinn(hit.lat, hit.lng):
        log_out_of_bbox_discard(address, original, hit)
        return None
    return hit.lat, hit.lng


def log_out_of_bbox_discard(query: str, original: str | None, hit: GeocodeHit) -> None:
    log.warning(
        "geocode out-of-bbox match discarded: query=%r original=%r lat=%s lng=%s",
        query,
        original or query,
        hit.lat,
        hit.lng,
    )
