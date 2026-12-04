from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.management import call_command
from django.test import TestCase

from trips.models import FuelStation

PRICES_HEADER = "OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price"
PLACES_HEADER = "USPS|GEOID|GEOIDFQ|ANSICODE|NAME|LSAD|FUNCSTAT|ALAND|AWATER|ALAND_SQMI|AWATER_SQMI|INTPTLAT|INTPTLONG"
FALLBACK_HEADER = "city,state,lat,lon"


def place(state, name, lat, lon):
    """A row in the Census Gazetteer places format."""
    return f"{state}|0100124|1600000US0100124|02403054|{name}|25|A|0|0|0|0|{lat}|{lon}"


class LoadStationsTests(TestCase):
    def load(self, prices, places=(), fallback=()):
        with TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            files = {
                "prices": ("prices.csv", PRICES_HEADER, prices),
                "places": ("places.txt", PLACES_HEADER, places),
                "fallback": ("fallback.csv", FALLBACK_HEADER, fallback),
            }
            for name, header, rows in files.values():
                (tmp / name).write_text("\n".join([header, *rows]) + "\n")
            out = StringIO()
            call_command("load_stations", stdout=out, **{arg: tmp / name for arg, (name, _, _) in files.items()})
            return out.getvalue()

    def test_loads_us_station_with_gazetteer_coordinates(self):
        self.load(
            ['7,WOODSHED OF BIG CABIN,"I-44, EXIT 283 & US-69",Abbeville,AL,307,3.00733333'],
            places=[place("AL", "Abbeville city", "31.565164", "-85.259165")],
        )

        station = FuelStation.objects.get()
        self.assertEqual(
            (station.opis_id, station.name, station.address, station.city, station.state),
            (7, "WOODSHED OF BIG CABIN", "I-44, EXIT 283 & US-69", "Abbeville", "AL"),
        )
        self.assertEqual((station.price, station.lat, station.lon), (3.00733333, 31.565164, -85.259165))

    def test_matches_census_designated_place(self):
        self.load(
            ["7,LOVES,I-40 EXIT 146,Ash Fork,AZ,307,3.0"],
            places=[place("AZ", "Ash Fork CDP", "35.218", "-112.484")],
        )

        station = FuelStation.objects.get()
        self.assertEqual((station.lat, station.lon), (35.218, -112.484))

    def test_matches_city_with_different_spelling(self):
        self.load(
            [
                "7,PILOT,I-70,Saint Louis,MO,307,3.0",
                "8,LOVES,I-65,Mc Calla,AL,308,3.1",
            ],
            places=[
                place("MO", "St. Louis city", "38.635", "-90.244"),
                place("AL", "McCalla CDP", "33.329", "-87.031"),
            ],
        )

        self.assertEqual(
            list(FuelStation.objects.order_by("opis_id").values_list("city", "lat", "lon")),
            [("Saint Louis", 38.635, -90.244), ("Mc Calla", 33.329, -87.031)],
        )

    def test_skips_city_with_ambiguous_name(self):
        output = self.load(
            ["7,PILOT,I-55 EXIT 240,Wilmington,IL,307,3.0"],
            places=[
                place("IL", "Wilmington city", "41.32", "-88.16"),
                place("IL", "Wilmington village", "39.48", "-90.49"),
            ],
        )

        self.assertFalse(FuelStation.objects.exists())
        self.assertIn("1 of them have an ambiguous city name.", output)

    def test_accepts_same_name_places_close_together(self):
        # About 4 miles apart: either point is well inside a 15-mile route corridor.
        self.load(
            ["7,PILOT,I-94,Waukesha,WI,307,3.0"],
            places=[
                place("WI", "Waukesha city", "43.01", "-88.23"),
                place("WI", "Waukesha CDP", "43.06", "-88.23"),
            ],
        )

        station = FuelStation.objects.get()
        self.assertIn((station.lat, station.lon), [(43.01, -88.23), (43.06, -88.23)])

    def test_skips_canadian_provinces(self):
        self.load(
            [
                "7,WOODSHED OF BIG CABIN,I-44,Abbeville,AL,307,3.0",
                "8,PETRO-CANADA,HWY 401,Kingston,ON,500,4.1",
            ],
            places=[place("AL", "Abbeville city", "31.565164", "-85.259165")],
        )

        self.assertEqual(list(FuelStation.objects.values_list("opis_id", flat=True)), [7])

    def test_duplicate_id_keeps_lowest_price(self):
        self.load(
            [
                "7,WOODSHED OF BIG CABIN,I-44,Abbeville,AL,307,3.5",
                "7,WOODSHED #2,I-44,Abbeville,AL,308,3.2",
                "7,WOODSHED #3,I-44,Abbeville,AL,309,3.4",
            ],
            places=[place("AL", "Abbeville city", "31.565164", "-85.259165")],
        )

        station = FuelStation.objects.get()
        self.assertEqual((station.price, station.name), (3.2, "WOODSHED #2"))

    def test_trims_city_whitespace_before_matching(self):
        self.load(
            ["7,WOODSHED OF BIG CABIN,I-44,Abbeville   ,AL,307,3.0"],
            places=[place("AL", "Abbeville city", "31.565164", "-85.259165")],
        )

        station = FuelStation.objects.get()
        self.assertEqual((station.city, station.lat, station.lon), ("Abbeville", 31.565164, -85.259165))

    def test_matches_city_ignoring_case(self):
        self.load(
            ["7,PILOT,US-83,Mcallen,TX,307,3.0"],
            places=[place("TX", "McAllen city", "26.217", "-98.243")],
        )

        station = FuelStation.objects.get()
        self.assertEqual((station.city, station.lat, station.lon), ("Mcallen", 26.217, -98.243))

    def test_uses_fallback_coordinates_when_city_not_in_gazetteer(self):
        self.load(
            ["7,LOVES,I-40 EXIT 146,Ash Fork,AZ,307,3.0"],
            fallback=["Ash Fork,AZ,35.217851,-112.491297"],
        )

        station = FuelStation.objects.get()
        self.assertEqual((station.lat, station.lon), (35.217851, -112.491297))

    def test_gazetteer_coordinates_win_over_fallback(self):
        self.load(
            ["7,WOODSHED OF BIG CABIN,I-44,Abbeville,AL,307,3.0"],
            places=[place("AL", "Abbeville city", "31.565164", "-85.259165")],
            fallback=["Abbeville,AL,34.0,-80.0"],
        )

        station = FuelStation.objects.get()
        self.assertEqual((station.lat, station.lon), (31.565164, -85.259165))

    def test_skips_station_without_coordinates_and_reports_count(self):
        output = self.load(
            [
                "7,WOODSHED OF BIG CABIN,I-44,Abbeville,AL,307,3.0",
                "8,NOWHERE STOP,I-10,Nowhere,AZ,308,3.1",
            ],
            places=[place("AL", "Abbeville city", "31.565164", "-85.259165")],
        )

        self.assertEqual(list(FuelStation.objects.values_list("opis_id", flat=True)), [7])
        self.assertIn("Loaded 1 stations; skipped 1 without coordinates.", output)

    def test_rerun_replaces_existing_stations(self):
        places = [place("AL", "Abbeville city", "31.565164", "-85.259165")]
        self.load(["7,WOODSHED OF BIG CABIN,I-44,Abbeville,AL,307,3.0"], places=places)

        self.load(
            [
                "7,WOODSHED OF BIG CABIN,I-44,Abbeville,AL,307,3.3",
                "9,KWIK TRIP #796,I-94,Abbeville,AL,420,3.2",
            ],
            places=places,
        )

        self.assertEqual(list(FuelStation.objects.order_by("opis_id").values_list("opis_id", "price")), [(7, 3.3), (9, 3.2)])
