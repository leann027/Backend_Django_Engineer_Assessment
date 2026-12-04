from unittest.mock import patch

import requests
from django.core.cache import cache
from django.test import Client, TestCase

from trips.tests.test_planner import NORTH_690_MILES, station


@patch("trips.planner.requests.post")
class TripEndpointTests(TestCase):
    def setUp(self):
        cache.clear()  # cached routes would leak between tests

    def test_returns_the_plan_as_json(self, post):
        post.return_value.json.return_value = NORTH_690_MILES
        station(1, 3.00, 40, -100)  # on the route, at mile 5 x 69 = 345

        response = self.client.get("/api/trip", {"start": "35,-100", "finish": "45,-100"})

        self.assertEqual(response.status_code, 200)
        trip = response.json()
        self.assertAlmostEqual(trip["route"]["miles"], 690)
        self.assertEqual(trip["route"]["geometry"], NORTH_690_MILES["features"][0]["geometry"])
        # A full tank covers 500 of the 690 miles: 69 - 50 = 19 gallons at $3.00.
        [stop] = trip["stops"]
        self.assertEqual(
            {k: stop[k] for k in ("name", "address", "city", "state", "lat", "lon", "price")},
            {"name": "STATION 1", "address": "I-27", "city": "Town", "state": "TX",
             "lat": 40, "lon": -100, "price": 3.00},
        )
        self.assertAlmostEqual(stop["mile"], 345)
        self.assertAlmostEqual(stop["gallons"], 19)
        self.assertAlmostEqual(stop["cost"], 57)
        self.assertAlmostEqual(trip["total_gallons"], 19)
        self.assertAlmostEqual(trip["total_cost"], 57)

    def test_reports_one_routing_call_and_the_assumptions(self, post):
        post.return_value.json.return_value = NORTH_690_MILES
        station(1, 3.00, 40, -100)

        trip = self.client.get("/api/trip", {"start": "35,-100", "finish": "45,-100"}).json()

        self.assertEqual(trip["routing_api_calls"], 1)
        self.assertEqual(
            trip["assumptions"],
            {"start_tank": "full", "max_range_miles": 500, "miles_per_gallon": 10},
        )

    def test_successful_trip_includes_map_url(self, post):
        post.return_value.json.return_value = NORTH_690_MILES
        station(1, 3.00, 40, -100)

        trip = self.client.get("/api/trip", {"start": "35,-100", "finish": "45,-100"}).json()

        self.assertEqual(trip["map_url"], "http://testserver/map?start=35%2C-100&finish=45%2C-100")

    def test_map_url_opens_the_map_page(self, post):
        response = self.client.get("http://testserver/map?start=35%2C-100&finish=45%2C-100")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/html; charset=utf-8")
        page = response.content.decode()
        self.assertIn("leaflet@1.9.4/dist/leaflet.js", page)
        self.assertIn("/api/trip", page)  # the page draws whatever the API answers for its own query
        post.assert_not_called()  # serving the page never routes; its fetch of /api/trip does

    def test_repeated_request_makes_no_routing_call(self, post):
        post.return_value.json.return_value = NORTH_690_MILES
        station(1, 3.00, 40, -100)
        query = {"start": "35,-100", "finish": "45,-100"}
        first = self.client.get("/api/trip", query).json()

        again = self.client.get("/api/trip", query).json()

        self.assertEqual(post.call_count, 1)
        self.assertEqual(again["routing_api_calls"], 0)
        self.assertEqual({**again, "routing_api_calls": 1}, first)

    def test_other_methods_return_405(self, post):
        # CSRF checks on, like a real API client: they must not turn the 405 into a 403
        response = Client(enforce_csrf_checks=True).post("/api/trip?start=35,-100&finish=45,-100")

        self.assertEqual(response.status_code, 405)
        post.assert_not_called()

    def test_missing_location_returns_400(self, post):
        response = self.client.get("/api/trip", {"start": "35,-100"})

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {"error": "Both start and finish are required."})
        post.assert_not_called()

    def test_unknown_location_returns_400(self, post):
        response = self.client.get("/api/trip", {"start": "Atlantis, ZZ", "finish": "45,-100"})

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json(),
            {"error": 'Not a known "City, ST" or "lat,lon" in the 48 contiguous states: Atlantis, ZZ'},
        )
        post.assert_not_called()

    def test_leg_without_reachable_station_returns_422(self, post):
        post.return_value.json.return_value = NORTH_690_MILES  # 690 miles and no station at all

        response = self.client.get("/api/trip", {"start": "35,-100", "finish": "45,-100"})

        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json(), {"error": "No fuel station within 500 miles after mile 0"})

    def test_routing_provider_failure_returns_502(self, post):
        post.side_effect = requests.Timeout("Read timed out")

        response = self.client.get("/api/trip", {"start": "35,-100", "finish": "45,-100"})

        self.assertEqual(response.status_code, 502)
        # A fixed message: nothing from the provider (or the request carrying the key) reaches the client.
        self.assertEqual(response.json(), {"error": "The routing provider is unavailable. Try again later."})

    def test_routing_provider_error_status_returns_502(self, post):
        post.return_value.status_code = 503
        post.return_value.raise_for_status.side_effect = requests.HTTPError("503 Server Error")

        response = self.client.get("/api/trip", {"start": "35,-100", "finish": "45,-100"})

        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json(), {"error": "The routing provider is unavailable. Try again later."})

    def test_unroutable_point_returns_400(self, post):
        # What ORS answered for a point in Lake Michigan, checked on 2026-12-04.
        post.return_value.status_code = 404
        post.return_value.json.return_value = {"error": {
            "code": 2010,
            "message": "Could not find routable point within a radius of 350.0 meters of specified coordinate 0: "
                       "-87.0000000 43.5000000.",
        }}
        post.return_value.raise_for_status.side_effect = requests.HTTPError("404 Client Error")

        response = self.client.get("/api/trip", {"start": "43.5,-87", "finish": "41.88,-87.63"})

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {"error": "No road found near the start or finish location."})

    def test_404_that_is_not_an_ors_error_returns_502(self, post):
        # e.g. a proxy page or a moved endpoint: a provider problem, not the client's
        post.return_value.status_code = 404
        post.return_value.json.side_effect = requests.JSONDecodeError("Expecting value", "<html>Not Found</html>", 0)
        post.return_value.raise_for_status.side_effect = requests.HTTPError("404 Client Error")

        response = self.client.get("/api/trip", {"start": "35,-100", "finish": "45,-100"})

        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json(), {"error": "The routing provider is unavailable. Try again later."})
