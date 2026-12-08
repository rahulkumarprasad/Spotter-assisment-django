"""Orchestrates resolve → route → station match → fuel optimize."""

from __future__ import annotations

import logging
from dataclasses import asdict

from django.conf import settings

from routing.services.optimize import FuelPlanError, plan_fuel_stops
from routing.services.resolve import Place, ResolveError, resolve_place
from routing.services.route import RouteError, fetch_route
from routing.services.stations import stations_along_route

logger = logging.getLogger(__name__)


class PlannerError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def build_route_plan(start_raw: str, finish_raw: str) -> dict:
    try:
        start: Place = resolve_place(start_raw)
        finish: Place = resolve_place(finish_raw)
    except ResolveError as exc:
        logger.warning("could not resolve endpoints: %s", exc)
        raise PlannerError(str(exc), status=400) from exc

    logger.info(
        "resolved start=%s via=%s finish=%s via=%s",
        start.label,
        start.source,
        finish.label,
        finish.source,
    )

    try:
        route = fetch_route(start.lat, start.lng, finish.lat, finish.lng)
    except RouteError as exc:
        logger.warning("driving route failed: %s", exc)
        raise PlannerError(str(exc), status=502) from exc

    logger.info(
        "driving route miles=%.1f duration_min=%.1f points=%d",
        route.distance_miles,
        route.duration_seconds / 60.0,
        len(route.coordinates),
    )

    matched = stations_along_route(route.coordinates, route.distance_miles)
    logger.info("stations in corridor=%d", len(matched))

    try:
        plan = plan_fuel_stops(matched, route.distance_miles)
    except FuelPlanError as exc:
        logger.warning("fuel plan infeasible: %s", exc)
        raise PlannerError(str(exc), status=422) from exc

    logger.info(
        "fuel plan stops=%d gallons=%.3f cost_usd=%.2f",
        len(plan.stops),
        plan.total_gallons,
        plan.total_cost_usd,
    )

    # GeoJSON LineString uses [lng, lat]
    geojson = {
        "type": "LineString",
        "coordinates": [[lng, lat] for lat, lng in route.coordinates],
    }

    return {
        "start": {
            "input": start_raw,
            "label": start.label,
            "lat": start.lat,
            "lng": start.lng,
            "resolved_via": start.source,
        },
        "finish": {
            "input": finish_raw,
            "label": finish.label,
            "lat": finish.lat,
            "lng": finish.lng,
            "resolved_via": finish.source,
        },
        "vehicle": {
            "max_range_miles": settings.MAX_RANGE_MILES,
            "mpg": settings.MPG,
            "tank_gallons": settings.MAX_RANGE_MILES / settings.MPG,
        },
        "distance_miles": round(route.distance_miles, 2),
        "duration_minutes": round(route.duration_seconds / 60.0, 1),
        "route": geojson,
        "candidate_stations_along_route": len(matched),
        "fuel_stops": [asdict(s) for s in plan.stops],
        "total_gallons_purchased": plan.total_gallons,
        "total_fuel_cost_usd": plan.total_cost_usd,
        "assumptions": {
            "starting_tank": "full",
            "corridor_miles": settings.CORRIDOR_MILES,
            "station_geocode": "city centroid from offline US cities table",
            "note": plan.message
            or "Purchases are only the fuel bought along the way; starting full tank is free.",
        },
    }
