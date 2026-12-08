"""Match fuel stations to a route corridor and project them to mile markers."""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np
from django.conf import settings
from scipy.spatial import cKDTree

from routing.models import FuelStation

logger = logging.getLogger(__name__)

EARTH_RADIUS_MILES = 3958.7613


@dataclass(frozen=True)
class RouteStation:
    station: FuelStation
    mile_marker: float
    distance_to_route_miles: float


def _to_radians(latlngs: np.ndarray) -> np.ndarray:
    return np.radians(latlngs)


def _haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    rlat1, rlon1, rlat2, rlon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    dlat = rlat2 - rlat1
    dlon = rlon2 - rlon1
    a = np.sin(dlat / 2) ** 2 + np.cos(rlat1) * np.cos(rlat2) * np.sin(dlon / 2) ** 2
    return float(2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(a)))


def _cumulative_route_miles(coords: list[tuple[float, float]]) -> np.ndarray:
    if not coords:
        return np.array([], dtype=float)
    miles = [0.0]
    for i in range(1, len(coords)):
        lat1, lon1 = coords[i - 1]
        lat2, lon2 = coords[i]
        miles.append(miles[-1] + _haversine_miles(lat1, lon1, lat2, lon2))
    return np.asarray(miles, dtype=float)


def stations_along_route(
    coords: list[tuple[float, float]],
    total_route_miles: float,
    corridor_miles: float | None = None,
) -> list[RouteStation]:
    """
    Return stations within `corridor_miles` of the polyline, ordered by
    distance along the route. Geometric path lengths are scaled to match
    OSRM's reported driving distance.
    """
    if len(coords) < 2:
        logger.debug("station match skipped: route has fewer than 2 points")
        return []

    corridor = corridor_miles if corridor_miles is not None else settings.CORRIDOR_MILES
    route_xy = np.asarray(coords, dtype=float)  # (n, 2) lat,lng
    cum = _cumulative_route_miles(coords)
    geom_total = float(cum[-1]) or 1.0
    scale = total_route_miles / geom_total

    # Bounding box prefilter (pad ~corridor + 0.2°)
    pad = max(corridor / 60.0, 0.15)
    min_lat, max_lat = float(route_xy[:, 0].min()) - pad, float(route_xy[:, 0].max()) + pad
    min_lng, max_lng = float(route_xy[:, 1].min()) - pad, float(route_xy[:, 1].max()) + pad

    qs = FuelStation.objects.filter(
        lat__gte=min_lat,
        lat__lte=max_lat,
        lng__gte=min_lng,
        lng__lte=max_lng,
    )
    stations = list(qs)
    if not stations:
        logger.debug("station match: no stations inside route bounding box")
        return []

    station_xy = np.array([[s.lat, s.lng] for s in stations], dtype=float)

    # Approximate local equirectangular projection in miles around route centroid
    lat0 = float(np.radians(route_xy[:, 0].mean()))
    route_rad = _to_radians(route_xy)
    station_rad = _to_radians(station_xy)
    route_plane = np.column_stack(
        [
            EARTH_RADIUS_MILES * np.cos(lat0) * (route_rad[:, 1] - route_rad[:, 1].mean()),
            EARTH_RADIUS_MILES * (route_rad[:, 0] - route_rad[:, 0].mean()),
        ]
    )
    station_plane = np.column_stack(
        [
            EARTH_RADIUS_MILES * np.cos(lat0) * (station_rad[:, 1] - route_rad[:, 1].mean()),
            EARTH_RADIUS_MILES * (station_rad[:, 0] - route_rad[:, 0].mean()),
        ]
    )

    tree = cKDTree(route_plane)
    dists, idxs = tree.query(station_plane, k=1)

    matched: list[RouteStation] = []
    for station, dist_mi, seg_idx in zip(stations, dists, idxs):
        if float(dist_mi) > corridor:
            continue
        mile = float(cum[int(seg_idx)] * scale)
        # Keep stations strictly between start and finish
        if mile <= 0.5 or mile >= total_route_miles - 0.5:
            continue
        matched.append(
            RouteStation(
                station=station,
                mile_marker=mile,
                distance_to_route_miles=float(dist_mi),
            )
        )

    matched.sort(key=lambda r: (r.mile_marker, r.station.retail_price))
    # Deduplicate near-identical mile markers: keep cheapest at each ~1-mile bucket
    deduped: list[RouteStation] = []
    for item in matched:
        if deduped and abs(item.mile_marker - deduped[-1].mile_marker) < 1.0:
            if item.station.retail_price < deduped[-1].station.retail_price:
                deduped[-1] = item
            continue
        deduped.append(item)
    logger.debug(
        "station match bbox=%d within_corridor=%d deduped=%d",
        len(stations),
        len(matched),
        len(deduped),
    )
    return deduped
