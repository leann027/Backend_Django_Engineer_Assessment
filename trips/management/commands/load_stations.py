import csv
import re
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from trips.models import FuelStation

DATA = Path(settings.BASE_DIR) / "data"
CANADIAN_PROVINCES = {"AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT"}


def place_name(gazetteer_name):
    """'Abbeville city' -> 'Abbeville': drop the trailing lowercase type words."""
    return re.sub(r"(\s+[a-z(][^A-Z]*)+$", "", gazetteer_name.strip())


class Command(BaseCommand):
    help = "Load fuel stations from the prices CSV, with coordinates from the Census Gazetteer."

    def add_arguments(self, parser):
        parser.add_argument("--prices", type=Path, default=DATA / "fuel-prices.csv")
        parser.add_argument("--places", type=Path, default=DATA / "2025_Gaz_place_national.txt")
        parser.add_argument("--fallback", type=Path, default=DATA / "city-coordinates-fallback.csv")

    def handle(self, *args, prices, places, fallback, **options):
        with open(places, encoding="utf-8") as f:
            coordinates = {
                (place_name(row["NAME"]).upper(), row["USPS"]):(float(row["INTPTLAT"]), float(row["INTPTLONG"]))
                for row in csv.DictReader(f, delimiter="|")
            }
        with open(fallback, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                coordinates[(row["city"].upper(), row["state"])] = (float(row["lat"]), float(row["lon"]))
        stations, without_coordinates = {}, set()
        with open(prices, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if row["State"] in CANADIAN_PROVINCES:
                    continue
                station = FuelStation(
                    opis_id=int(row["OPIS Truckstop ID"]),
                    name=row["Truckstop Name"],
                    address=row["Address"],
                    city=row["City"].strip(),
                    state=row["State"],
                    price=float(row["Retail Price"]),
                )
                key = (station.city.upper(), station.state)
                if key not in coordinates:
                    without_coordinates.add(station.opis_id)
                    continue
                station.lat, station.lon = coordinates[key]
                # Duplicated IDs share the address but differ in price: keep the cheapest.
                if station.opis_id not in stations or station.price < stations[station.opis_id].price:
                    stations[station.opis_id] = station
        with transaction.atomic():
            FuelStation.objects.all().delete()
            FuelStation.objects.bulk_create(stations.values())
        self.stdout.write(f"Loaded {len(stations)} stations; skipped {len(without_coordinates)} without coordinates.")
