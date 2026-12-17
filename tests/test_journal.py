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
from journal import BEAN_PROFILE_SCHEMA, GRINDER_USED_COLUMN, SCHEMA, brew_ratio, brew_rows, connect, group_by_day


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
            body = urlencode({"token": self.app.token, **fields}, doseq=True).encode()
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
            "bean_roast_level": "Medium-light", "bean_tasting_notes": "Blackcurrant", "bean_origin": "Nyeri, Kenya",
        })
        body = response["body"]
        self.assertEqual(response["status"], 200)
        self.assertIn('selected>Kenya</option>', body)
        self.assertIn('value="22"', body)
        self.assertIn("My draft", body)
        self.assertIn("Aroma 3 out of 5", body)
        with connect(self.path) as db:
            bean = db.execute("SELECT roast_level, tasting_notes, origin FROM beans WHERE name = 'Kenya'").fetchone()
        self.assertEqual(tuple(bean), ("Medium-light", "Blackcurrant", "Nyeri, Kenya"))

    def test_bean_roast_level_and_tasting_notes(self):
        fields = {"bean_name": "House blend", "bean_roast_level": "Medium-dark", "bean_tasting_notes": "Cocoa & plum\nSweet finish"}
        invalid = self.request("/beans/new", {**fields, "bean_roast_level": "Unknown"})
        self.assertEqual(invalid["status"], 422)
        self.assertIn("Cocoa &amp; plum", invalid["body"])

        saved = self.request("/beans/new", fields)
        self.assertEqual(saved["status"], 303)
        self.app = JournalApp(self.path)
        self.client = validator(self.app)
        body = self.request(saved["headers"]["Location"])["body"]
        self.assertIn("Medium-dark", body)
        self.assertIn("Cocoa &amp; plum\nSweet finish", body)
        self.assertIn("Medium-dark", self.request("/beans")["body"])

    def test_add_origin_to_an_existing_bean(self):
        brew_path = self.log()["headers"]["Location"]
        bean_path = f"/beans/{self.bean_id}"
        self.assertIn(f'href="{bean_path}/edit">Edit bean', self.request(bean_path)["body"])
        self.assertIn('name="bean_origin"', self.request(bean_path + "/edit")["body"])
        edited = self.request(bean_path + "/edit", {
            "bean_name": "El Paraíso", "bean_roaster": "Example Roaster", "bean_roast_date": "2026-12-01",
            "bean_origin": "  Cauca, Colombia  ",
        })
        self.assertEqual(edited["status"], 303)
        self.assertIn("Cauca, Colombia", self.request(bean_path)["body"])
        self.assertIn("Cauca, Colombia", self.request("/beans")["body"])
        self.assertIn('name="bean_origin" type="text" value="Cauca, Colombia"', self.request(bean_path + "/edit")["body"])
        self.assertIn(brew_path, self.request(bean_path)["body"])

    def test_remove_bean_preserves_brews_and_hides_it_from_bean_dropdowns(self):
        saved = self.log(dose="18", yield_grams="36")
        brew_path = saved["headers"]["Location"]
        other_bean_id = self.add_bean("Other bean")
        other_brew_path = self.log(bean_id=other_bean_id)["headers"]["Location"]
        bean_path = f"/beans/{self.bean_id}"
        self.assertIn(bean_path + "/remove", self.request(bean_path)["body"])
        removed = self.request(bean_path + "/remove", {})
        self.assertEqual(removed["status"], 303)
        self.assertIn("Removed from saved beans", self.request(removed["headers"]["Location"])["body"])
        self.assertNotIn("El Paraíso", self.request("/beans")["body"])
        self.assertNotIn("El Paraíso", self.request("/brews/new")["body"])
        self.assertNotIn("El Paraíso", self.request(brew_path + "/repeat")["body"])
        history = self.request("/history")["body"]
        self.assertNotIn(f'<option value="{self.bean_id}"', history)
        self.assertIn(f'<option value="{other_bean_id}">Other bean</option>', history)
        self.assertIn(brew_path, history)
        filtered = self.request(f"/history?bean={self.bean_id}")["body"]
        self.assertIn(brew_path, filtered)
        self.assertNotIn(other_brew_path, filtered)
        self.assertIn("Showing past brews for El Paraíso.", filtered)
        self.assertNotIn(f'<option value="{self.bean_id}"', filtered)
        self.assertIn("El Paraíso", self.request(brew_path)["body"])
        self.assertEqual(self.log()["status"], 422)

        edit = self.request(brew_path + "/edit")["body"]
        bean_dropdown = edit.split('<select id="bean_id"', 1)[1].split("</select>", 1)[0]
        self.assertNotIn(f'<option value="{self.bean_id}"', bean_dropdown)
        self.assertIn('<option value="keep" selected>Keep current bean</option>', bean_dropdown)
        self.assertIn("This brew used El Paraíso", edit)
        self.assertEqual(self.request(brew_path + "/edit", {
            "bean_id": "keep", "method": "espresso", "brewed_at": "2026-12-12T11:10", "notes": "Still editable",
        })["status"], 303)
        edited = self.request(brew_path)["body"]
        self.assertIn("Still editable", edited)
        self.assertIn("El Paraíso", edited)

        self.assertEqual(self.request(bean_path + "/restore", {})["status"], 303)
        self.assertIn("El Paraíso", self.request("/beans")["body"])
        self.assertIn("El Paraíso", self.request("/brews/new")["body"])
        self.assertIn(f'<option value="{self.bean_id}">El Paraíso', self.request("/history")["body"])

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

    def test_brew_grinder_is_saved_and_copied_separately_from_grind_setting(self):
        self.assertIn('name="grinder_used"', self.request("/brews/new")["body"])
        self.assertNotIn('name="grinder_used"', self.request("/recipes/new")["body"])
        stored = self.log(grinder="18 clicks", grinder_used="  Hand grinder  ")
        self.assertEqual(stored["status"], 303)
        path = stored["headers"]["Location"]
        self.app = JournalApp(self.path)
        self.client = validator(self.app)
        stored_detail = self.request(path)["body"]
        self.assertIn("Grinder used</dt><dd>Hand grinder", stored_detail)
        self.assertIn("Grinder setting</dt><dd>18 clicks", stored_detail)
        for mode in ("edit", "repeat"):
            form = self.request(f"{path}/{mode}")["body"]
            self.assertIn('name="grinder_used" type="text" value="Hand grinder"', form)
            self.assertIn('name="grinder" type="text" value="18 clicks"', form)
        updated = self.request(path + "/edit", {
            "bean_id": self.bean_id, "method": "espresso", "brewed_at": "2026-12-12T11:10",
            "grinder": "18 clicks", "grinder_used": "",
        })
        self.assertEqual(updated["status"], 303)
        self.assertNotIn("Grinder used</dt>", self.request(path)["body"])

    def test_save_recipe_and_start_new_brew(self):
        self.assertIn('<a href="/recipes" aria-current="page">Recipes</a>', self.request("/recipes")["body"])
        brew_path = self.log(
            "pour-over", brewed_at="2025-12-12T11:10", dose="20", water_grams="320",
            dripper="V60", impression="Balanced", notes="Cocoa", body="5",
        )["headers"]["Location"]
        save_path = brew_path + "/save-recipe"
        self.assertIn(save_path, self.request(brew_path)["body"])
        self.assertIn('value="Pour-over recipe"', self.request(save_path)["body"])
        self.assertEqual(self.request(save_path, {"recipe_name": "   "})["status"], 422)
        saved = self.request(save_path, {"recipe_name": "Morning V60"})
        self.assertEqual(saved["status"], 303)
        recipe_path = saved["headers"]["Location"]
        self.assertIn(recipe_path, self.request("/recipes")["body"])
        self.assertEqual(self.request(brew_path + "/delete", {})["status"], 303)

        self.app = JournalApp(self.path)
        self.client = validator(self.app)
        detail = self.request(recipe_path)["body"]
        self.assertIn("Morning V60", detail)
        self.assertIn("Coffee-to-water ratio</dt><dd>1 : 16", detail)
        self.assertNotIn("Cocoa", detail)

        from_recipe = recipe_path + "/brew"
        form = self.request(from_recipe)["body"]
        self.assertIn(f'action="{from_recipe}"', form)
        self.assertIn('<option value="" selected>Choose a bean</option>', form)
        self.assertIn('value="pour-over" selected', form)
        self.assertIn('value="20.0"', form)
        self.assertIn('value="320.0"', form)
        self.assertIn('value="V60"', form)
        self.assertNotIn('value="2025-12-12T11:10"', form)
        self.assertIn('data-ratings=",,,," hidden', form)
        self.assertNotIn('value="Balanced" selected', form)

        new_brew = self.request(from_recipe, {
            "bean_id": self.bean_id, "method": "pour-over", "dose": "20", "water_grams": "320",
            "dripper": "V60", "brewed_at": datetime.now().isoformat(timespec="minutes"),
        })
        self.assertEqual(new_brew["status"], 303)
        self.assertEqual(self.request(recipe_path + "/delete", {})["status"], 303)
        self.assertEqual(self.request(recipe_path)["status"], 404)
        self.assertEqual(self.request(new_brew["headers"]["Location"])["status"], 200)

    def test_create_recipe_directly_without_logging_a_brew(self):
        with connect(self.path) as db:
            db.execute("DELETE FROM beans")
        path = "/recipes/new"
        self.assertIn('href="/recipes/new">+ New recipe', self.request("/recipes")["body"])
        form = self.request(path)["body"]
        self.assertIn('action="/recipes/new"', form)
        self.assertNotIn('name="brewed_at"', form)
        self.assertNotIn('name="notes"', form)
        self.assertNotIn('name="bean_id"', form)
        self.assertNotIn("Add a bean", form)

        espresso = {
            "recipe_name": "Morning espresso", "method": "espresso",
            "dose": "18", "yield_grams": "36", "water_grams": "ignored", "duration": "28",
        }
        invalid = self.request(path, {**espresso, "dose": "-18"})
        self.assertEqual(invalid["status"], 422)
        self.assertIn("Coffee dose must be greater than zero", invalid["body"])
        self.assertIn('value="Morning espresso"', invalid["body"])
        for overrides in ({"recipe_name": ""}, {"method": ""}):
            with self.subTest(overrides=overrides):
                self.assertEqual(self.request(path, {**espresso, **overrides})["status"], 422)
        saved = self.request(path, espresso)
        self.assertEqual(saved["status"], 303)
        detail = self.request(saved["headers"]["Location"])["body"]
        self.assertIn("Coffee-to-yield ratio</dt><dd>1 : 2", detail)
        self.assertNotIn("Water poured</dt>", detail)

        pour_over = {"recipe_name": "Morning V60", "method": "pour-over", "dose": "20", "water_grams": "320", "dripper": "V60"}
        saved = self.request(path, pour_over)
        self.assertEqual(saved["status"], 303)
        recipe_path = saved["headers"]["Location"]
        self.assertIn("Coffee-to-water ratio</dt><dd>1 : 16", self.request(recipe_path)["body"])
        self.assertIn('value="320.0"', self.request(recipe_path + "/brew")["body"])
        self.assertIn("Add a bean", self.request(recipe_path + "/brew")["body"])
        with connect(self.path) as db:
            self.assertEqual(brew_rows(db), [])

    def test_pour_over_ratio_grind_size_and_ordered_steps(self):
        path = "/recipes/new"
        fields = {
            "recipe_name": "Pulse pour", "method": "pour-over",
            "dose": "20", "water_ratio": "20:300", "temperature": "93", "grind_size": "Medium-coarse",
            "step_title": ["Wet grounds", "Pause", "Second pour"],
            "step_start_seconds": ["0", "", "45"],
            "step_water_grams": ["60", "", "60"],
            "step_instructions": ["Pour gently", "Watch the bed drain", ""],
        }
        invalid = self.request(path, {**fields, "water_ratio": "0:15"})
        self.assertEqual(invalid["status"], 422)
        self.assertIn("Watch the bed drain", invalid["body"])
        invalid_time = self.request(path, {**fields, "step_start_seconds": ["0", "", "-5"]})
        self.assertEqual(invalid_time["status"], 422)
        self.assertIn("Step 3 start time", invalid_time["body"])
        saved = self.request(path, fields)
        self.assertEqual(saved["status"], 303)
        recipe_url = saved["headers"]["Location"]

        self.app = JournalApp(self.path)
        self.client = validator(self.app)
        detail = self.request(recipe_url)["body"]
        self.assertIn("Coffee-to-water ratio</dt><dd>1 : 15", detail)
        self.assertIn("Grind size</dt><dd>Medium-coarse", detail)
        self.assertIn("Water temperature</dt><dd>93 °C", detail)
        self.assertIn("Start at 0:00 · 60 g water · 60 g total water", detail)
        self.assertIn('<strong>Pause</strong><p class="support">60 g total water</p>', detail)
        self.assertIn("Start at 0:45 · 60 g water · 120 g total water", detail)
        self.assertLess(detail.index("Wet grounds"), detail.index("Pause"))
        self.assertLess(detail.index("Pause"), detail.index("Second pour"))
        log = self.request(recipe_url + "/brew")["body"]
        self.assertIn('name="water_grams" type="text" value="300"', log)
        self.assertIn('name="grinder" type="text" value="Medium-coarse"', log)

        edit = recipe_url + "/edit"
        edit_form = self.request(edit)["body"]
        self.assertIn('value="Medium-coarse" selected', edit_form)
        self.assertIn('name="water_ratio" type="text" value="1:15"', edit_form)
        self.assertNotIn('name="bean_id"', edit_form)
        self.assertIn('value="Second pour"', edit_form)
        self.assertEqual(self.request(edit, {
            **fields, "water_ratio": "16", "step_title": ["Final pour"],
            "step_start_seconds": ["120"], "step_water_grams": ["100"], "step_instructions": [""],
        })["status"], 303)
        updated = self.request(recipe_url)["body"]
        self.assertIn("Coffee-to-water ratio</dt><dd>1 : 16", updated)
        self.assertIn("Final pour", updated)
        self.assertIn("100 g water · 100 g total water", updated)
        self.assertNotIn("Second pour", updated)
        self.assertEqual(self.request(recipe_url + "/delete", {})["status"], 303)
        with connect(self.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM recipe_steps").fetchone()[0], 0)

    def test_scale_recipe_by_coffee_or_water_and_log_the_scaled_amounts(self):
        saved = self.request("/recipes/new", {
            "recipe_name": "Pulse pour", "method": "pour-over", "dose": "20", "water_ratio": "1:15",
            "temperature": "93", "step_title": ["Bloom", "Wait", "Finish pouring"],
            "step_start_seconds": ["0", "", "45"], "step_water_grams": ["60", "", "240"],
        })
        path = saved["headers"]["Location"]
        original = self.request(path)["body"]
        self.assertIn("Coffee dose</dt><dd>20 g", original)
        self.assertIn("300 g total water", original)
        self.assertIn("Scale recipe", original)

        coffee = self.request(path + "?scale_by=coffee&amount=30")["body"]
        self.assertIn("Coffee dose</dt><dd>30 g", coffee)
        self.assertIn("Water poured</dt><dd>450 g", coffee)
        self.assertIn("Water temperature</dt><dd>93 °C", coffee)
        self.assertIn("90 g water · 90 g total water", coffee)
        self.assertIn('<strong>Wait</strong><p class="support">90 g total water</p>', coffee)
        self.assertIn("Start at 0:45 · 360 g water · 450 g total water", coffee)
        self.assertIn(f'href="{path}/brew?scale_by=coffee&amp;amount=30">Log scaled brew', coffee)

        water = self.request(path + "?scale_by=water&amount=225")["body"]
        self.assertIn("Coffee dose</dt><dd>15 g", water)
        self.assertIn("Start at 0:45 · 180 g water · 225 g total water", water)
        draft = self.request(path + "/brew?scale_by=water&amount=225")["body"]
        self.assertIn('name="dose" type="text" value="15.0"', draft)
        self.assertIn('name="water_grams" type="text" value="225.0"', draft)
        logged = self.request(path + "/brew", {
            "bean_id": self.bean_id, "method": "pour-over", "brewed_at": datetime.now().isoformat(timespec="minutes"),
            "dose": "15.0", "water_grams": "225.0",
        })
        self.assertEqual(logged["status"], 303)
        self.assertIn("Water poured</dt><dd>225 g", self.request(logged["headers"]["Location"])["body"])
        self.assertEqual(self.request(path + "?scale_by=coffee&amount=0")["status"], 422)
        self.assertEqual(self.request(path)["body"], original)

    def test_scale_recipe_using_pour_total_for_missing_water_weight(self):
        saved = self.request("/recipes/new", {
            "recipe_name": "Two pours", "method": "pour-over", "dose": "16",
            "step_title": ["Bloom", "Second pour"], "step_water_grams": ["40", "200"],
        })
        path = saved["headers"]["Location"]
        scaled = self.request(path + "?scale_by=water&amount=360")["body"]
        self.assertIn("Coffee-to-water ratio</dt><dd>1 : 15", scaled)
        self.assertIn("Coffee dose</dt><dd>24 g", scaled)
        self.assertIn("300 g water · 360 g total water", scaled)

        incomplete = self.request("/recipes/new", {"recipe_name": "No ratio", "method": "pour-over"})
        incomplete_path = incomplete["headers"]["Location"]
        self.assertIn("Add a coffee-to-water ratio", self.request(incomplete_path)["body"])
        self.assertEqual(self.request(incomplete_path + "?scale_by=water&amount=300")["status"], 422)

    def test_existing_recipes_and_beans_survive_schema_updates(self):
        self.path = self.path.with_name("legacy.sqlite3")
        with connect(self.path) as db:
            legacy_schema = SCHEMA.replace(f",\n    {BEAN_PROFILE_SCHEMA}", "").replace(
                "bean_id INTEGER REFERENCES beans(id)", "bean_id INTEGER NOT NULL REFERENCES beans(id)"
            ).replace(f"    {GRINDER_USED_COLUMN},\n", "")
            db.executescript(legacy_schema)
            db.execute("INSERT INTO beans (id, name) VALUES (1, 'Existing bean')")
            db.execute("""INSERT INTO brews (id, bean_id, method, brewed_at, grinder)
                          VALUES (1, 1, 'pour-over', '2026-12-12T11:10+00:00', '5')""")
            db.execute("""INSERT INTO recipes (id, name, bean_id, method, dose, grinder, dripper)
                          VALUES (7, 'Existing recipe', 1, 'pour-over', 20, '5', 'V60')""")
            db.execute("INSERT INTO pour_over_settings VALUES (7, 15, 'Medium')")
            db.execute("INSERT INTO recipe_steps VALUES (7, 0, 'Bloom', 'Pour gently', 0, 60)")

        self.app = JournalApp(self.path)
        self.client = validator(self.app)
        detail = self.request("/recipes/7")["body"]
        self.assertIn("Existing recipe", detail)
        self.assertIn("Coffee-to-water ratio</dt><dd>1 : 15", detail)
        self.assertIn("Pour gently", detail)
        self.assertNotIn("Existing bean", detail)
        self.assertIn("Existing bean", self.request("/beans")["body"])
        older_brew = self.request("/brews/1")["body"]
        self.assertIn("Grinder setting</dt><dd>5", older_brew)
        self.assertNotIn("Grinder used</dt>", older_brew)
        self.assertEqual(self.request("/recipes/new", {"recipe_name": "New recipe", "method": "espresso"})["status"], 303)
        with connect(self.path) as db:
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(db.execute("SELECT bean_id FROM recipes WHERE id = 7").fetchone()[0], 1)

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
