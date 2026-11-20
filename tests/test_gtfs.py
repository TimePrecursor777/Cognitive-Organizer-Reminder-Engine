import io
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))

from core import gtfs  # noqa: E402

# A tiny made-up timetable (not real BUSIT data): route 26 runs Hamilton Transport Centre -> Wintec -> Uni.
FILES = {
    "stops.txt": "stop_id,stop_code,stop_name\nA,1001,Transport Centre\nB,1002,Wintec\nC,1003,University\n",
    "routes.txt": "route_id,route_short_name,route_long_name\nR26,26,Uni Express\nR5,5,Other\n",
    "trips.txt": ("route_id,service_id,trip_id,trip_headsign\n"
                  "R26,WK,t1,University\nR26,WK,t2,University\nR26,WK,t3,University\nR26,LATE,t4,University\n"
                  "R5,WK,t5,Elsewhere\n"),
    "stop_times.txt": ("trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
                       "t1,07:30:00,07:30:00,A,1\nt1,07:40:00,07:40:00,B,2\nt1,07:55:00,07:55:00,C,3\n"
                       "t2,08:00:00,08:00:00,A,1\nt2,08:10:00,08:10:00,B,2\nt2,08:25:00,08:25:00,C,3\n"
                       "t3,08:30:00,08:30:00,A,1\nt3,08:40:00,08:40:00,B,2\nt3,08:55:00,08:55:00,C,3\n"
                       "t4,24:10:00,24:10:00,A,1\nt4,24:25:00,24:25:00,C,2\n"
                       "t5,08:05:00,08:05:00,A,1\n"),
    "calendar.txt": ("service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
                     "WK,1,1,1,1,1,0,0,20260101,20261231\nLATE,0,0,0,0,1,0,0,20260101,20261231\n"),
    "calendar_dates.txt": "service_id,date,exception_type\nWK,20261125,2\n",  # no weekday service on Wed 25 Nov
}
# Friday 20 Nov 2026 is a weekday
FRI = lambda h, m=0: datetime(2026, 11, 20, h, m, tzinfo=timezone.utc)


def build(tmp):
    zpath = Path(tmp) / "busit.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        for name, text in FILES.items():
            zf.writestr(name, text)
    db = Path(tmp) / "busit.db"
    counts = gtfs.import_zip(zpath, db)
    return gtfs.Timetable(db), counts, zpath, db


class GtfsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tt, self.counts, self.zip, self.db = build(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_import_counts_and_reimport_replaces(self):
        self.assertEqual(self.counts, {"stops": 3, "routes": 2, "trips": 5, "stop_times": 12})
        gtfs.import_zip(self.zip, self.db)  # again: no duplicates
        self.assertEqual(gtfs.Timetable(self.db).conn.execute("SELECT COUNT(*) FROM stop_times").fetchone()[0], 12)

    def test_not_a_gtfs_zip(self):
        bad = Path(self.tmp.name) / "bad.zip"
        with zipfile.ZipFile(bad, "w") as zf:
            zf.writestr("readme.txt", "hi")
        with self.assertRaises(ValueError):
            gtfs.import_zip(bad, Path(self.tmp.name) / "x.db")

    def test_find_stops(self):
        self.assertEqual([s[1] for s in self.tt.find_stops("wintec")], ["Wintec"])
        self.assertEqual(self.tt.find_stops("1003")[0][0], "C")

    def test_next_departures_in_order_and_route_filter(self):
        deps = self.tt.departures("A", FRI(7, 45), limit=3)
        self.assertEqual([(d.at.hour, d.at.minute) for d in deps], [(8, 0), (8, 5), (8, 30)])
        only26 = self.tt.departures("A", FRI(7, 45), limit=5, route="26")
        self.assertEqual({d.route for d in only26}, {"26"})

    def test_weekend_has_no_weekday_service(self):
        sat = datetime(2026, 11, 21, 7, 0, tzinfo=timezone.utc)
        self.assertEqual([d for d in self.tt.departures("A", sat) if d.route == "5"], [])

    def test_service_exception_removes_a_day(self):
        wed = datetime(2026, 11, 25, 7, 0, tzinfo=timezone.utc)
        today_26 = [d for d in self.tt.departures("A", wed, limit=10) if d.at.day == 25]
        self.assertEqual(today_26, [])

    def test_after_midnight_trip_belongs_to_the_previous_service_day(self):
        sat_early = datetime(2026, 11, 21, 0, 5, tzinfo=timezone.utc)
        deps = self.tt.departures("A", sat_early, limit=2)
        self.assertEqual((deps[0].route, deps[0].at), ("26", datetime(2026, 11, 21, 0, 10, tzinfo=timezone.utc)))

    def test_plan_picks_the_latest_bus_that_still_arrives_in_time(self):
        j = self.tt.plan("A", "C", FRI(8, 30))  # t2 arrives 08:25, t3 arrives 08:55 (too late)
        self.assertEqual((j.route, j.leaves, j.arrives), ("26", FRI(8, 0), FRI(8, 25)))
        self.assertEqual(self.tt.plan("A", "C", FRI(8, 55)).leaves, FRI(8, 30))

    def test_plan_none_when_nothing_arrives_in_time_or_wrong_direction(self):
        self.assertIsNone(self.tt.plan("A", "C", FRI(7, 0)))
        self.assertIsNone(self.tt.plan("C", "A", FRI(9, 0)))  # buses don't run backwards

    def test_is_loaded(self):
        self.assertTrue(self.tt.is_loaded())
        self.assertFalse(gtfs.Timetable(Path(self.tmp.name) / "empty.db").is_loaded())


if __name__ == "__main__":
    unittest.main()
