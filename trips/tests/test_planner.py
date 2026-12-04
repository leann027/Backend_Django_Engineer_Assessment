from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase

from trips.models import FuelStation
from trips.planner import InvalidLocation, plan_trip


def ors_route(points, miles):
    """A fake OpenRouteService GeoJSON directions response; `points` are (lat, lon)."""
    return {
        "features": [{
            "geometry": {"type": "LineString", "coordinates": [[lon, lat] for lat, lon in points]},
            "properties": {"summary": {"distance": miles * 1609.344, "duration": 0}},
        }]
    }


def station(opis_id, price, lat, lon):
    return FuelStation.objects.create(
        opis_id=opis_id, name=f"STATION {opis_id}", address="I-27", city="Town", state="TX",
        price=price, lat=lat, lon=lon,
    )


# Due north along longitude -100, from latitude 35 to 45: 10 degrees x 69 miles = 690 miles.
NORTH_690_MILES = ors_route([(35, -100), (40, -100), (45, -100)], 690)


@patch("trips.planner.requests.post")
class PlanTripTests(TestCase):
    def setUp(self):
        cache.clear()  # cached routes would leak between tests

    def test_plans_trip_between_coordinates_with_one_routing_call(self, post):
        post.return_value.json.return_value = NORTH_690_MILES
        station(1, 4.00, 38, -100)  # on the route, at mile 3 x 69 = 207
        station(2, 3.00, 40, -100.1)  # ~5 miles west of the route, beside mile 5 x 69 = 345

        trip = plan_trip("35,-100", "45,-100")

        self.assertEqual(post.call_count, 1)
        self.assertEqual(post.call_args.kwargs["json"]["coordinates"], [[-100, 35], [-100, 45]])
        self.assertAlmostEqual(trip["route"]["miles"], 690)
        self.assertEqual(trip["route"]["geometry"], NORTH_690_MILES["features"][0]["geometry"])
        # A full tank covers 500 of the 690 miles: 69 - 50 = 19 gallons, bought at the cheaper station 2.
        [stop] = trip["stops"]
        self.assertEqual(stop["name"], "STATION 2")
        self.assertAlmostEqual(stop["mile"], 345)
        self.assertAlmostEqual(stop["gallons"], 19)
        self.assertAlmostEqual(stop["cost"], 19 * 3.00)
        self.assertAlmostEqual(trip["total_gallons"], 19)
        self.assertAlmostEqual(trip["total_cost"], 57)

    def test_ignores_stations_outside_the_corridor(self, post):
        post.return_value.json.return_value = NORTH_690_MILES
        station(1, 4.00, 38, -100)  # on the route, at mile 207
        station(2, 2.00, 40, -100.4)  # 0.4 x 69 x cos(40°) = ~21 miles west of the route: outside the 15-mile corridor

        trip = plan_trip("35,-100", "45,-100")

        [stop] = trip["stops"]
        self.assertEqual(stop["name"], "STATION 1")
        self.assertAlmostEqual(stop["cost"], 19 * 4.00)

    def test_station_miles_follow_the_routing_distance(self, post):
        # The geometry measures 690 miles, but ORS says the road is 700 miles long.
        post.return_value.json.return_value = ors_route([(35, -100), (40, -100), (45, -100)], 700)
        station(1, 3.00, 40, -100)  # halfway along the geometry

        trip = plan_trip("35,-100", "45,-100")

        [stop] = trip["stops"]
        self.assertAlmostEqual(stop["mile"], 350)  # halfway along the 700-mile road
        self.assertAlmostEqual(stop["gallons"], 70 - 50)

    def test_station_beside_a_diagonal_route_sits_at_its_perpendicular_foot(self, post):
        post.return_value.json.return_value = ors_route([(36, -104), (44, -96)], 800)
        # 5 miles off the segment's midpoint (40, -100), at a right angle measured in miles (1° lon = 69 x cos 40°).
        station(1, 3.00, 39.955933, -99.924906)

        trip = plan_trip("36,-104", "44,-96")

        [stop] = trip["stops"]
        self.assertAlmostEqual(stop["mile"], 400, delta=0.1)  # halfway along the 800-mile road
        self.assertAlmostEqual(stop["gallons"], 80 - 50)

    def test_repeated_trip_makes_no_routing_call(self, post):
        post.return_value.json.return_value = NORTH_690_MILES
        station(2, 3.00, 40, -100.1)
        first = plan_trip("35,-100", "45,-100")

        again = plan_trip("35,-100", "45,-100")

        self.assertEqual(post.call_count, 1)
        self.assertEqual(again["routing_api_calls"], 0)
        self.assertEqual({**again, "routing_api_calls": 1}, first)  # same plan; only the call count differs

    def test_resolves_city_names_missing_from_gazetteer_with_fallback_coordinates(self, post):
        post.return_value.json.return_value = ors_route([(35, -100), (36, -100)], 69)

        plan_trip("Nashville, TN", "Amarillo, TX")

        # The Gazetteer only has "Nashville-Davidson metropolitan government (balance)"; the fallback CSV has
        # "Nashville,TN,36.236907,-86.834683".
        self.assertEqual(post.call_args.kwargs["json"]["coordinates"][0], [-86.834683, 36.236907])

    def test_unknown_city_is_invalid_location(self, post):
        with self.assertRaisesMessage(InvalidLocation, "Nowhereville, TX"):
            plan_trip("Amarillo, TX", "Nowhereville, TX")

        self.assertEqual(post.call_count, 0)

    def test_city_outside_contiguous_us_is_invalid_location(self, post):
        with self.assertRaisesMessage(InvalidLocation, "Anchorage, AK"):
            plan_trip("Anchorage, AK", "Amarillo, TX")

        self.assertEqual(post.call_count, 0)

    def test_coordinates_outside_contiguous_us_are_invalid_location(self, post):
        with self.assertRaisesMessage(InvalidLocation, "21.3069,-157.8583"):  # Honolulu
            plan_trip("35,-100", "21.3069,-157.8583")

        self.assertEqual(post.call_count, 0)

    def test_ambiguous_city_is_invalid_location(self, post):
        # Gazetteer: "Wilmington city" (41.32, -88.16) and "Wilmington village" (39.48, -90.49), ~175 miles apart.
        with self.assertRaisesMessage(InvalidLocation, "Wilmington, IL"):
            plan_trip("Wilmington, IL", "Amarillo, TX")

        self.assertEqual(post.call_count, 0)

    def test_resolves_city_names_to_gazetteer_coordinates(self, post):
        post.return_value.json.return_value = ors_route([(35, -100), (36, -100)], 69)

        plan_trip("Amarillo, TX", "Chicago, IL")

        # Interior points of "Amarillo city" (TX) and "Chicago city" (IL) in the 2025 Gazetteer, as [lon, lat].
        self.assertEqual(
            post.call_args.kwargs["json"]["coordinates"], [[-101.830194, 35.199903], [-87.684939, 41.837045]]
        )
