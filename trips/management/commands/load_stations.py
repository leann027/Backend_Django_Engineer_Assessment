import csv
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from trips.geo import city_key, read_gazetteer
from trips.models import FuelStation

DATA = Path(settings.BASE_DIR) / "data"
CANADIAN_PROVINCES = {"AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT"}


class Command(BaseCommand):
    help = "Load fuel stations from the prices CSV, with coordinates from the Census Gazetteer."

    def add_arguments(self, parser):
        parser.add_argument("--prices", type=Path, default=DATA / "fuel-prices.csv")
        parser.add_argument("--places", type=Path, default=DATA / "2025_Gaz_place_national.txt")
        parser.add_argument("--fallback", type=Path, default=DATA / "city-coordinates-fallback.csv")

    def handle(self, *args, prices, places, fallback, **options):
        coordinates, ambiguous = read_gazetteer(places)
        with open(fallback, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                coordinates.setdefault((city_key(row["city"]), row["state"]), (float(row["lat"]), float(row["lon"])))
        stations, without_coordinates, with_ambiguous_city = {}, set(), set()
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
                key = (city_key(station.city), station.state)
                if key not in coordinates:
                    without_coordinates.add(station.opis_id)
                    if key in ambiguous:
                        with_ambiguous_city.add(station.opis_id)
                    continue
                station.lat, station.lon = coordinates[key]
                # Duplicated IDs share the address but differ in price: keep the cheapest.
                if station.opis_id not in stations or station.price < stations[station.opis_id].price:
                    stations[station.opis_id] = station
        with transaction.atomic():
            FuelStation.objects.all().delete()
            FuelStation.objects.bulk_create(stations.values())
        self.stdout.write(f"Loaded {len(stations)} stations; skipped {len(without_coordinates)} without coordinates.")
        self.stdout.write(f"{len(with_ambiguous_city)} of them have an ambiguous city name.")
