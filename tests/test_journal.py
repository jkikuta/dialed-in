import os
import tempfile
import time
import unittest
from datetime import datetime
from io import BytesIO
from pathlib import Path
from urllib.parse import urlencode
from wsgiref.util import setup_testing_defaults
from wsgiref.validate import validator

from app import JournalApp
from journal import brew_ratio, brew_rows, connect, group_by_day


class RatioTests(unittest.TestCase):
    def test_espresso_and_pour_over_ratios(self):
        self.assertEqual(brew_ratio(18, 36), 2)
        self.assertEqual(brew_ratio(20, 320), 16)
        for dose, output in ((None, 36), (18, 0), (-1, 10), (1e-308, 1e308)):
            with self.subTest(dose=dose, output=output):
                self.assertIsNone(brew_ratio(dose, output))


class JournalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "journal.sqlite3"
        self.app = JournalApp(self.path)
        self.client = validator(self.app)
        self.bean_id = self.add_bean("El Paraíso", "Example Roaster")

    def request(self, path, fields=None):
        route, _, query = path.partition("?")
        environ = {}
        setup_testing_defaults(environ)
        environ.update(PATH_INFO=route, QUERY_STRING=query, HTTP_HOST="localhost")
        if fields is not None:
            body = urlencode({"token": self.app.token, **fields}).encode()
            environ.update(REQUEST_METHOD="POST", CONTENT_LENGTH=str(len(body)))
            environ["wsgi.input"] = BytesIO(body)
        result = {}

        def start_response(status, headers, exc_info=None):
            result.update(status=int(status[:3]), headers=dict(headers))

        response = self.client(environ, start_response)
        try:
            result["body"] = b"".join(response).decode()
        finally:
            response.close()
        return result

    def add_bean(self, name, roaster=""):
        response = self.request("/beans/new", {"bean_name": name, "bean_roaster": roaster, "bean_roast_date": "2026-12-01"})
        self.assertEqual(response["status"], 303)
        return int(response["headers"]["Location"].split("/")[-1])

    def log(self, method="espresso", **overrides):
        return self.request("/brews/new", {
            "bean_id": self.bean_id,
            "method": method,
            "brewed_at": datetime.now().isoformat(timespec="minutes"),
            **overrides,
        })

    def test_minimal_and_detailed_brews_persist(self):
        for method in ("espresso", "pour-over"):
            self.assertEqual(self.log(method)["status"], 303)
        self.assertEqual(self.log("espresso", dose="18", yield_grams="36", water_grams="bad", grinder="5", duration="28.5", aroma="4")["status"], 303)
        response = self.log("pour-over", dose="20,0", water_grams="320", yield_grams="bad",
                            dripper="V60", temperature="94", aroma="1", acidity="2",
                            sweetness="3", body="4", finish="5", notes="<bright>")
        self.assertEqual(response["status"], 303)
        path = response["headers"]["Location"]

        self.app = JournalApp(self.path)
        self.client = validator(self.app)
        body = self.request(path)["body"]
        self.assertIn("Coffee-to-water ratio</dt><dd>1 : 16", body)
        self.assertIn("Aroma 1 out of 5, Acidity 2 out of 5, Sweetness 3 out of 5, Body 4 out of 5, Finish 5 out of 5", body)
        self.assertIn("&lt;bright&gt;", body)
        self.assertNotIn("Beverage yield</dt>", body)
        with connect(self.path) as db:
            rows = brew_rows(db)
            self.assertEqual(len(rows), 4)
            detailed_espresso = next(row for row in rows if row["yield_grams"] == 36)
            self.assertIsNone(detailed_espresso["water_grams"])
            self.assertEqual(detailed_espresso["duration"], 28.5)
        partial = self.request(f"/brews/{detailed_espresso['id']}")["body"]
        self.assertIn("Aroma 4 out of 5, Acidity unrated", partial)

    def test_validation_and_failed_save_preserve_draft(self):
        for overrides in ({"dose": "-1"}, {"duration": "0"}, {"yield_grams": "1e999"},
                          {"dose": "20abc"}, {"finish": "6"}, {"method": ""}, {"bean_id": ""}):
            with self.subTest(overrides=overrides):
                response = self.log(notes="Keep these notes", **overrides)
                self.assertEqual(response["status"], 422)
                self.assertIn("Keep these notes", response["body"])
        with connect(self.path) as db:
            db.executescript("""
                CREATE TRIGGER reject_brew BEFORE INSERT ON brews
                BEGIN SELECT RAISE(ABORT, 'simulated save failure'); END;
            """)
        response = self.log(notes="Try this again")
        self.assertEqual(response["status"], 503)
        self.assertIn("Your draft is still here", response["body"])
        self.assertIn("Try this again", response["body"])
        with connect(self.path) as db:
            self.assertEqual(brew_rows(db), [])
            db.execute("DROP TRIGGER reject_brew")
        self.assertEqual(self.log(notes="Try this again")["status"], 303)

    def test_add_bean_inside_brew_form_keeps_recipe(self):
        response = self.request("/brews/new", {
            "action": "add-bean", "bean_name": "Kenya", "dose": "22",
            "method": "pour-over", "notes": "My draft", "aroma": "3",
        })
        body = response["body"]
        self.assertEqual(response["status"], 200)
        self.assertIn('selected>Kenya</option>', body)
        self.assertIn('value="22"', body)
        self.assertIn("My draft", body)
        self.assertIn("Aroma 3 out of 5", body)

    def test_edit_filter_repeat_and_delete(self):
        saved = self.log("espresso", dose="18", yield_grams="39", impression="Balanced", notes="Cocoa", aroma="5")
        path = saved["headers"]["Location"]
        self.assertIn("El Paraíso", self.request("/")["body"])
        self.assertIn("1 : 2.167", self.request("/history?method=espresso")["body"])
        self.assertNotIn(path, self.request("/history?method=pour-over")["body"])
        self.assertIn(path, self.request(f"/history?bean={self.bean_id}")["body"])
        self.assertNotIn(path, self.request(f"/history?bean={self.add_bean('Other')}")["body"])
        self.assertIn(path, self.request(f"/beans/{self.bean_id}")["body"])

        repeat = self.request(path + "/repeat")["body"]
        self.assertIn('action="/brews/new"', repeat)
        self.assertIn('value="18.0"', repeat)
        self.assertIn('value="39.0"', repeat)
        self.assertIn('data-ratings=",,,," hidden', repeat)
        self.assertNotIn("Cocoa", repeat)
        self.assertNotIn('value="Balanced" selected', repeat)

        edited = self.request(path + "/edit", {
            "bean_id": self.bean_id, "method": "pour-over", "brewed_at": "2026-12-12T11:10",
            "dose": "20", "water_grams": "320", "yield_grams": "ignored", "finish": "5",
        })
        self.assertEqual(edited["status"], 303)
        self.assertNotIn(path, self.request("/")["body"])
        self.assertIn(path, self.request("/history?method=pour-over")["body"])
        self.assertIn("Finish 5 out of 5", self.request(path)["body"])

        self.assertEqual(self.request(path + "/delete", {"token": "wrong"})["status"], 403)
        self.assertEqual(self.request(path + "/delete", {})["status"], 303)
        self.assertEqual(self.request(path)["status"], 404)
        self.assertNotIn(path, self.request("/history")["body"])

    def test_groups_on_local_midnight_not_utc_midnight(self):
        previous = os.environ.get("TZ")
        try:
            os.environ["TZ"] = "America/Los_Angeles"
            time.tzset()
            self.assertEqual(self.log(brewed_at="2026-12-10T23:59")["status"], 303)
            self.assertEqual(self.log(brewed_at="2026-12-11T00:00")["status"], 303)
            with connect(self.path) as db:
                rows = brew_rows(db)
            self.assertEqual(rows[0]["brewed_at"][:10], rows[1]["brewed_at"][:10])
            groups = group_by_day(rows)
            self.assertEqual([day.isoformat() for day, _ in groups], ["2026-12-11", "2026-12-10"])
        finally:
            if previous is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = previous
            time.tzset()


if __name__ == "__main__":
    unittest.main()
