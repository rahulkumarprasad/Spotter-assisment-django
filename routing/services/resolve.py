"""Resolve start/finish inputs to coordinates with minimal external calls."""

from __future__ import annotations

import logging
from dataclasses import dataclass

import requests
from django.conf import settings
from django.core.cache import cache

from routing.services.cities import lookup_place_name

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Place:
    lat: float
    lng: float
    label: str
    source: str  # "latlng" | "offline" | "nominatim"


class ResolveError(ValueError):
    pass


def _parse_latlng(text: str) -> Place | None:
    parts = text.split(",")
    if len(parts) != 2:
        return None
    try:
        lat = float(parts[0].strip())
        lng = float(parts[1].strip())
    except ValueError:
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0):
        raise ResolveError(f"Coordinates out of range: {text}")
    return Place(lat=lat, lng=lng, label=f"{lat:.5f},{lng:.5f}", source="latlng")


def _nominatim_geocode(query: str) -> Place:
    cache_key = f"nominatim:{query.strip().lower()}"
    cached = cache.get(cache_key)
    if cached:
        logger.debug("nominatim cache hit query=%r", query)
        return Place(**cached)

    logger.info("nominatim lookup query=%r", query)

    url = f"{settings.NOMINATIM_BASE_URL}/search"
    params = {
        "q": query,
        "format": "json",
        "limit": 1,
        "countrycodes": "us",
    }
    headers = {"User-Agent": settings.NOMINATIM_USER_AGENT}
    try:
        resp = requests.get(url, params=params, headers=headers, timeout=20)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as exc:
        logger.warning("nominatim request failed query=%r error=%s", query, exc)
        raise ResolveError(f"Geocoding failed for '{query}': {exc}") from exc

    if not data:
        logger.info("nominatim returned no results query=%r", query)
        raise ResolveError(f"Could not geocode location: {query}")

    hit = data[0]
    place = Place(
        lat=float(hit["lat"]),
        lng=float(hit["lon"]),
        label=hit.get("display_name") or query,
        source="nominatim",
    )
    cache.set(cache_key, place.__dict__, timeout=60 * 60 * 24 * 7)
    return place


def resolve_place(raw: str) -> Place:
    """Resolve a place name or lat,lng string. Prefers offline cities, then Nominatim."""
    text = (raw or "").strip()
    if not text:
        raise ResolveError("Location is required")

    latlng = _parse_latlng(text)
    if latlng:
        logger.debug("resolved %r via latlng", text)
        return latlng

    offline = lookup_place_name(text)
    if offline:
        lat, lng, label = offline
        logger.debug("resolved %r via offline cities -> %s", text, label)
        return Place(lat=lat, lng=lng, label=label, source="offline")

    return _nominatim_geocode(text)
