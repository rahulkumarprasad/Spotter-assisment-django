"""Offline US city → (lat, lng) lookup built from data/uscities.csv."""

from __future__ import annotations

import csv
import logging
import re
from functools import lru_cache
from pathlib import Path

from django.conf import settings

logger = logging.getLogger(__name__)

_NORM_RE = re.compile(r"[^a-z0-9]+")


def _normalize(text: str) -> str:
    return _NORM_RE.sub("", text.strip().lower())


@lru_cache(maxsize=1)
def load_city_index() -> dict[tuple[str, str], tuple[float, float]]:
    """Map (normalized_city, state) → (lat, lng). First row wins on duplicates."""
    path: Path = settings.US_CITIES_CSV_PATH
    index: dict[tuple[str, str], tuple[float, float]] = {}
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            city = (row.get("city") or "").strip()
            state = (row.get("state_id") or "").strip().upper()
            if not city or len(state) != 2:
                continue
            try:
                lat = float(row["lat"])
                lng = float(row["lng"])
            except (KeyError, TypeError, ValueError):
                continue
            key = (_normalize(city), state)
            index.setdefault(key, (lat, lng))
    logger.info("loaded %s US cities from %s", f"{len(index):,}", path.name)
    return index


def lookup_city(city: str, state: str) -> tuple[float, float] | None:
    state = state.strip().upper()
    if len(state) != 2:
        return None
    return load_city_index().get((_normalize(city), state))


def lookup_place_name(place: str) -> tuple[float, float, str] | None:
    """
    Resolve 'City, ST' or 'City ST' against the offline city table.
    Returns (lat, lng, display_name) or None.
    """
    place = place.strip()
    if not place:
        return None

    # "City, ST"
    if "," in place:
        city_part, _, rest = place.partition(",")
        tokens = rest.strip().split()
        if tokens:
            state = tokens[0].upper()
            coords = lookup_city(city_part, state)
            if coords:
                return coords[0], coords[1], f"{city_part.strip()}, {state}"
        return None

    # "City ST"
    parts = place.rsplit(None, 1)
    if len(parts) == 2 and len(parts[1]) == 2 and parts[1].isalpha():
        city_part, state = parts[0], parts[1].upper()
        coords = lookup_city(city_part, state)
        if coords:
            return coords[0], coords[1], f"{city_part.strip()}, {state}"
    return None
