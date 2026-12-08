"""Load fuel-prices-for-be-assessment.csv into FuelStation with offline geocoding."""

from __future__ import annotations

import csv
import logging
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from routing.models import FuelStation
from routing.services.cities import load_city_index, lookup_city

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Import truck-stop fuel prices and attach city-centroid coordinates"

    def add_arguments(self, parser):
        parser.add_argument(
            "--csv",
            type=str,
            default=str(settings.FUEL_CSV_PATH),
            help="Path to fuel prices CSV",
        )
        parser.add_argument(
            "--replace",
            action="store_true",
            help="Delete existing FuelStation rows before import",
        )

    def handle(self, *args, **options):
        path = Path(options["csv"])
        if not path.exists():
            logger.error("fuel import aborted: CSV not found at %s", path)
            raise CommandError(f"CSV not found: {path}")

        logger.info("fuel import starting csv=%s replace=%s", path, options["replace"])
        self.stdout.write("Loading offline US city index…")
        index = load_city_index()
        self.stdout.write(self.style.SUCCESS(f"  {len(index):,} city/state keys"))

        if options["replace"]:
            deleted, _ = FuelStation.objects.all().delete()
            self.stdout.write(f"Cleared {deleted} existing stations")

        created = 0
        skipped = 0
        missing_geo = 0
        seen_ids: set[int] = set()
        batch: list[FuelStation] = []

        with path.open(newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            required = {
                "OPIS Truckstop ID",
                "Truckstop Name",
                "City",
                "State",
                "Retail Price",
            }
            if not required.issubset(set(reader.fieldnames or [])):
                logger.error(
                    "fuel import aborted: missing columns have=%s",
                    reader.fieldnames,
                )
                raise CommandError(
                    f"CSV missing columns. Have={reader.fieldnames}, need={sorted(required)}"
                )

            for row in reader:
                try:
                    opis_id = int(float(row["OPIS Truckstop ID"]))
                    price = float(row["Retail Price"])
                except (TypeError, ValueError):
                    skipped += 1
                    continue

                if opis_id in seen_ids:
                    skipped += 1
                    continue
                seen_ids.add(opis_id)

                city = (row.get("City") or "").strip()
                state = (row.get("State") or "").strip().upper()
                coords = lookup_city(city, state)
                if not coords:
                    missing_geo += 1
                    skipped += 1
                    continue

                lat, lng = coords
                rack_raw = (row.get("Rack ID") or "").strip()
                rack_id = int(float(rack_raw)) if rack_raw else None

                batch.append(
                    FuelStation(
                        opis_id=opis_id,
                        name=(row.get("Truckstop Name") or "").strip()[:255],
                        address=(row.get("Address") or "").strip()[:512],
                        city=city[:128],
                        state=state[:2],
                        rack_id=rack_id,
                        retail_price=price,
                        lat=lat,
                        lng=lng,
                    )
                )

                if len(batch) >= 500:
                    with transaction.atomic():
                        FuelStation.objects.bulk_create(batch, ignore_conflicts=True)
                    created += len(batch)
                    batch.clear()

        if batch:
            with transaction.atomic():
                FuelStation.objects.bulk_create(batch, ignore_conflicts=True)
            created += len(batch)

        total = FuelStation.objects.count()
        logger.info(
            "fuel import done inserted=%s skipped=%s missing_geocode=%s db_total=%s",
            created,
            skipped,
            missing_geo,
            total,
        )
        self.stdout.write(self.style.SUCCESS(
            f"Import done. inserted≈{created}, skipped={skipped}, "
            f"missing_geocode={missing_geo}, db_total={total}"
        ))
