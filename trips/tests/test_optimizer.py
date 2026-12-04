from django.test import SimpleTestCase

from trips.optimizer import NoReachableStation, plan_fuel_stops


class PlanFuelStopsTests(SimpleTestCase):
    def test_trip_within_range_needs_no_stops(self):
        plan = plan_fuel_stops(300, [(100, 3.0, 1)])

        self.assertEqual(plan, {"stops": [], "total_gallons": 0, "total_cost": 0})

    def test_buys_only_enough_fuel_to_finish(self):
        # Arrives at mile 400 with 10 gal left; needs 30 gal for the last 300 mi.
        plan = plan_fuel_stops(700, [(400, 3.0, 1)])

        self.assertEqual(plan["stops"], [{"station_id": 1, "mile": 400, "gallons": 20, "cost": 60}])
        self.assertEqual(plan["total_gallons"], 20)
        self.assertEqual(plan["total_cost"], 60)

    def test_skips_pricier_station_when_cheaper_one_is_reachable(self):
        # Mile 450 ($3) is reachable on the starting tank, so mile 200 ($4) is skipped.
        # Arrives at 450 with 5 gal; needs 25 gal for the last 250 mi.
        plan = plan_fuel_stops(700, [(200, 4.0, 1), (450, 3.0, 2)])

        self.assertEqual(plan["stops"], [{"station_id": 2, "mile": 450, "gallons": 20, "cost": 60}])
        self.assertEqual(plan["total_cost"], 60)

    def test_buys_just_enough_to_reach_next_cheaper_station(self):
        # Mile 600 is out of reach of the starting tank, so it must stop at 300 ($4).
        # At 300: 20 gal left, needs 30 to reach 600 -> buys 10. At 600: empty, buys 40 for the last 400 mi.
        plan = plan_fuel_stops(1000, [(300, 4.0, 1), (600, 3.0, 2)])

        self.assertEqual(plan["stops"], [
            {"station_id": 1, "mile": 300, "gallons": 10, "cost": 40},
            {"station_id": 2, "mile": 600, "gallons": 40, "cost": 120},
        ])
        self.assertEqual(plan["total_gallons"], 50)
        self.assertEqual(plan["total_cost"], 160)

    def test_fills_up_when_stations_ahead_are_pricier(self):
        # At 400 ($3): 10 gal left, only a $5 station ahead -> fills the tank (40 gal).
        # At 800: 10 gal left, needs 40 for the last 400 mi -> buys 30 at $5.
        plan = plan_fuel_stops(1200, [(400, 3.0, 1), (800, 5.0, 2)])

        self.assertEqual(plan["stops"], [
            {"station_id": 1, "mile": 400, "gallons": 40, "cost": 120},
            {"station_id": 2, "mile": 800, "gallons": 30, "cost": 150},
        ])
        self.assertEqual(plan["total_gallons"], 70)
        self.assertEqual(plan["total_cost"], 270)

    def test_stops_at_cheaper_station_even_when_destination_is_in_range(self):
        # At 450 ($4) the destination is reachable, but 600 ($3) is cheaper:
        # buys 10 gal to get there (5 left, 15 needed), then 30 gal at $3 for the last 300 mi.
        plan = plan_fuel_stops(900, [(450, 4.0, 1), (600, 3.0, 2)])

        self.assertEqual(plan["stops"], [
            {"station_id": 1, "mile": 450, "gallons": 10, "cost": 40},
            {"station_id": 2, "mile": 600, "gallons": 30, "cost": 90},
        ])
        self.assertEqual(plan["total_cost"], 130)

    def test_heads_to_nearest_cheaper_station_not_cheapest(self):
        # At 450 ($4): goes to 550 ($3.50), the first cheaper one, not 850 ($3).
        # 450: 5 left, needs 10 -> buys 5. 550: empty, needs 30 to reach 850 -> buys 30.
        # 850: empty, needs 35 for the last 350 mi -> buys 35.
        plan = plan_fuel_stops(1200, [(450, 4.0, 1), (550, 3.5, 2), (850, 3.0, 3)])

        self.assertEqual(plan["stops"], [
            {"station_id": 1, "mile": 450, "gallons": 5, "cost": 20},
            {"station_id": 2, "mile": 550, "gallons": 30, "cost": 105},
            {"station_id": 3, "mile": 850, "gallons": 35, "cost": 105},
        ])
        self.assertEqual(plan["total_gallons"], 70)
        self.assertEqual(plan["total_cost"], 230)

    def test_raises_when_no_station_within_range(self):
        # The only station is at mile 600, beyond the 500-mile starting tank.
        with self.assertRaises(NoReachableStation):
            plan_fuel_stops(1000, [(600, 3.0, 1)])
