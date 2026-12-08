from __future__ import annotations

import logging
import time

from django.http import HttpRequest, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from routing.services.planner import PlannerError, build_route_plan

logger = logging.getLogger(__name__)

@require_GET
def health(request: HttpRequest) -> JsonResponse:
    return JsonResponse({"status": "ok"})


@require_GET
def route_api(request: HttpRequest) -> JsonResponse:
    start = request.GET.get("start", "").strip()
    finish = request.GET.get("finish", "").strip()
    if not start or not finish:
        logger.warning("route rejected: missing start or finish")
        return JsonResponse(
            {
                "error": "Query params 'start' and 'finish' are required",
                "example": "/api/route/?start=Chicago,%20IL&finish=Los%20Angeles,%20CA",
            },
            status=400,
        )

    logger.info("route request start=%r finish=%r", start, finish)
    started = time.perf_counter()
    try:
        payload = build_route_plan(start, finish)
    except PlannerError as exc:
        elapsed_ms = (time.perf_counter() - started) * 1000
        logger.warning(
            "route failed status=%s elapsed_ms=%.0f error=%s",
            exc.status,
            elapsed_ms,
            exc.message,
        )
        return JsonResponse({"error": exc.message}, status=exc.status)
    except Exception as exc:  # noqa: BLE001 — surface unexpected errors cleanly
        logger.exception("route unexpected error start=%r finish=%r", start, finish)
        return JsonResponse({"error": f"Unexpected server error: {exc}"}, status=500)

    elapsed_ms = (time.perf_counter() - started) * 1000
    logger.info(
        "route ok miles=%.1f stops=%d cost_usd=%.2f candidates=%d elapsed_ms=%.0f",
        payload["distance_miles"],
        len(payload["fuel_stops"]),
        payload["total_fuel_cost_usd"],
        payload["candidate_stations_along_route"],
        elapsed_ms,
    )
    return JsonResponse(payload)


def home(request: HttpRequest):
    return render(request, "home.html")
