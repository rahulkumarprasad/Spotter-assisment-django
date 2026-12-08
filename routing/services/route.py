"""OSRM routing client — ideally one external call per request."""

from __future__ import annotations

import logging
from dataclasses import dataclass

import requests
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)


class RouteError(ValueError):
    pass


@dataclass(frozen=True)
class RouteResult:
    distance_miles: float
    duration_seconds: float
    coordinates: list[tuple[float, float]]  # (lat, lng) along the route


def fetch_route(start_lat: float, start_lng: float, end_lat: float, end_lng: float) -> RouteResult:
    cache_key = (
        f"osrm:{start_lat:.5f},{start_lng:.5f}->{end_lat:.5f},{end_lng:.5f}"
    )
    cached = cache.get(cache_key)
    if cached:
        logger.debug("osrm cache hit %s", cache_key)
        return RouteResult(
            distance_miles=cached["distance_miles"],
            duration_seconds=cached["duration_seconds"],
            coordinates=[(c[0], c[1]) for c in cached["coordinates"]],
        )

    # OSRM expects lon,lat
    coords = f"{start_lng},{start_lat};{end_lng},{end_lat}"
    url = f"{settings.OSRM_BASE_URL}/route/v1/driving/{coords}"
    params = {"overview": "full", "geometries": "geojson"}
    logger.info("osrm request %s", coords)

    try:
        resp = requests.get(url, params=params, timeout=30)
        resp.raise_for_status()
        payload = resp.json()
    except requests.RequestException as exc:
        logger.warning("osrm request failed coords=%s error=%s", coords, exc)
        raise RouteError(f"Routing request failed: {exc}") from exc

    if payload.get("code") != "Ok" or not payload.get("routes"):
        logger.warning("osrm returned no route coords=%s code=%s", coords, payload.get("code"))
        raise RouteError(f"No driving route found ({payload.get('code')})")

    route = payload["routes"][0]
    meters = float(route["distance"])
    seconds = float(route["duration"])
    # GeoJSON is [lon, lat]
    line = route["geometry"]["coordinates"]
    latlngs = [(float(lat), float(lon)) for lon, lat in line]

    result = RouteResult(
        distance_miles=meters / 1609.344,
        duration_seconds=seconds,
        coordinates=latlngs,
    )
    cache.set(
        cache_key,
        {
            "distance_miles": result.distance_miles,
            "duration_seconds": result.duration_seconds,
            "coordinates": result.coordinates,
        },
        timeout=60 * 60,
    )
    logger.info(
        "osrm ok miles=%.1f points=%d",
        result.distance_miles,
        len(result.coordinates),
    )
    return result
