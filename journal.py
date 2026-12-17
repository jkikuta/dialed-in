"""SQLite storage and brew validation for the coffee journal."""

import math
import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone
from itertools import zip_longest

METHODS = {"espresso": "Espresso", "pour-over": "Pour-over"}
IMPRESSIONS = ("Too sour", "Too bitter", "Balanced", "Mixed or unsure")
ROAST_LEVELS = ("Light", "Medium-light", "Medium", "Medium-dark", "Dark")
ATTRIBUTES = tuple(name.lower() for name in ("Aroma", "Acidity", "Sweetness", "Body", "Finish"))
NUMBERS = {
    "dose": "Coffee dose",
    "duration": "Brew duration",
    "temperature": "Water temperature",
    "yield_grams": "Beverage yield",
    "water_grams": "Water poured",
}
RECIPE_NAME_LIMIT = 120
GRINDER_NAME_LIMIT = 120
GRIND_SIZES = ("Extra coarse", "Coarse", "Medium-coarse", "Medium", "Medium-fine", "Fine", "Extra fine")
STEP_FIELDS = ("title", "instructions", "start_seconds", "water_grams")
STEP_INPUTS = tuple(f"step_{field}" for field in STEP_FIELDS)
MAX_STEPS = 40
RECIPE_FIELDS = (
    "method", "dose", "grinder", "duration", "temperature",
    "yield_grams", "water_grams", "dripper",
)
BREW_SETUP_FIELDS = ("bean_id", *RECIPE_FIELDS, "grinder_used")
BREW_FIELDS = (*BREW_SETUP_FIELDS, "brewed_at", "impression", "notes", *ATTRIBUTES)
GRINDER_USED_COLUMN = "grinder_used TEXT NOT NULL DEFAULT ''"
BEAN_FIELDS = ("name", "roaster", "roast_date", "roast_level", "tasting_notes", "origin")
BEAN_PROFILE_COLUMNS = {
    "roast_level": "TEXT NOT NULL DEFAULT ''",
    "tasting_notes": "TEXT NOT NULL DEFAULT ''",
    "archived": "INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1))",
    "origin": "TEXT NOT NULL DEFAULT ''",
}
BEAN_PROFILE_SCHEMA = ",\n    ".join(f"{name} {definition}" for name, definition in BEAN_PROFILE_COLUMNS.items())
RECIPE_SCHEMA = """
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    bean_id INTEGER REFERENCES beans(id),
    method TEXT NOT NULL CHECK (method IN ('espresso', 'pour-over')),
    dose REAL,
    grinder TEXT NOT NULL,
    duration REAL,
    temperature REAL,
    yield_grams REAL,
    water_grams REAL,
    dripper TEXT NOT NULL
"""
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS beans (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    roaster TEXT NOT NULL DEFAULT '',
    roast_date TEXT,
    {BEAN_PROFILE_SCHEMA}
);
CREATE TABLE IF NOT EXISTS brews (
    id INTEGER PRIMARY KEY,
    bean_id INTEGER NOT NULL REFERENCES beans(id),
    method TEXT NOT NULL CHECK (method IN ('espresso', 'pour-over')),
    brewed_at TEXT NOT NULL,
    dose REAL,
    grinder TEXT NOT NULL DEFAULT '',
    {GRINDER_USED_COLUMN},
    duration REAL,
    temperature REAL,
    yield_grams REAL,
    water_grams REAL,
    dripper TEXT NOT NULL DEFAULT '',
    impression TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    aroma INTEGER CHECK (aroma BETWEEN 1 AND 5),
    acidity INTEGER CHECK (acidity BETWEEN 1 AND 5),
    sweetness INTEGER CHECK (sweetness BETWEEN 1 AND 5),
    body INTEGER CHECK (body BETWEEN 1 AND 5),
    finish INTEGER CHECK (finish BETWEEN 1 AND 5)
);
CREATE INDEX IF NOT EXISTS brews_by_date ON brews (brewed_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS brews_by_bean ON brews (bean_id);
CREATE TABLE IF NOT EXISTS recipes ({RECIPE_SCHEMA});
CREATE TABLE IF NOT EXISTS pour_over_settings (
    recipe_id INTEGER PRIMARY KEY REFERENCES recipes(id) ON DELETE CASCADE,
    water_ratio REAL,
    grind_size TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS recipe_steps (
    recipe_id INTEGER NOT NULL REFERENCES pour_over_settings(recipe_id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    title TEXT NOT NULL,
    instructions TEXT NOT NULL,
    start_seconds INTEGER,
    water_grams REAL,
    PRIMARY KEY (recipe_id, position)
);
"""
BREW_SELECT = """
SELECT brews.*, beans.name AS bean_name, beans.roaster, beans.archived AS bean_archived
FROM brews JOIN beans ON brews.bean_id = beans.id
"""
RECIPE_SELECT = """
SELECT recipes.*, pour_over_settings.water_ratio, pour_over_settings.grind_size
FROM recipes
LEFT JOIN pour_over_settings ON pour_over_settings.recipe_id = recipes.id
"""


class InvalidForm(ValueError):
    pass


@contextmanager
def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys = ON")
        with db:
            yield db
    finally:
        db.close()


def initialize_schema(db):
    db.executescript(SCHEMA)
    with db:
        db.execute("BEGIN IMMEDIATE")
        bean_columns = {column["name"] for column in db.execute("PRAGMA table_info(beans)")}
        for name, definition in BEAN_PROFILE_COLUMNS.items():
            if name not in bean_columns:
                db.execute(f"ALTER TABLE beans ADD COLUMN {name} {definition}")
        if not db.execute("SELECT 1 FROM pragma_table_info('brews') WHERE name = 'grinder_used'").fetchone():
            db.execute(f"ALTER TABLE brews ADD COLUMN {GRINDER_USED_COLUMN}")

    required_bean = '''SELECT 1 FROM pragma_table_info('recipes') WHERE name = 'bean_id' AND "notnull"'''
    if db.execute(required_bean).fetchone() is None:
        return

    # Rebuild the parent table without cascading deletion of its recipe steps.
    db.execute("PRAGMA foreign_keys = OFF")
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute(required_bean).fetchone() is None:
                return
            db.execute(f"CREATE TABLE recipes_migration ({RECIPE_SCHEMA})")
            columns = ", ".join(("id", "name", "bean_id", *RECIPE_FIELDS))
            db.execute(f"INSERT INTO recipes_migration ({columns}) SELECT {columns} FROM recipes")
            db.execute("DROP TABLE recipes")
            db.execute("ALTER TABLE recipes_migration RENAME TO recipes")
            if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise sqlite3.IntegrityError("Recipe migration failed the foreign-key check.")
    finally:
        db.execute("PRAGMA foreign_keys = ON")


def local_datetime(timestamp):
    return datetime.fromisoformat(timestamp).astimezone()


def group_by_day(brews):
    days = {}
    for brew in brews:
        day = local_datetime(brew["brewed_at"]).date()
        days.setdefault(day, []).append(brew)
    return sorted(days.items(), reverse=True)


def brew_ratio(dose, output):
    if not dose or not output or dose <= 0 or output <= 0:
        return None
    ratio = output / dose
    return ratio if math.isfinite(ratio) and ratio > 0 else None


def _number(text, label):
    if not text:
        return None
    normalized = text.replace(",", ".")
    if not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", normalized):
        raise InvalidForm(f"{label} must be a number.")
    value = float(normalized)
    if not math.isfinite(value) or value <= 0:
        raise InvalidForm(f"{label} must be greater than zero and finite.")
    return value


def validate_bean(form):
    name = form.get("bean_name", "").strip()
    if not name:
        raise InvalidForm("Enter a name for the bean.")
    roaster = form.get("bean_roaster", "").strip()
    roast_date = form.get("bean_roast_date", "").strip()
    if roast_date:
        try:
            roast_date = date.fromisoformat(roast_date).isoformat()
        except ValueError:
            raise InvalidForm("Enter a valid roast date.") from None
    roast_level = form.get("bean_roast_level", "")
    if roast_level and roast_level not in ROAST_LEVELS:
        raise InvalidForm("Choose an available roast level.")
    tasting_notes = form.get("bean_tasting_notes", "").strip()
    if len(tasting_notes) > 4000:
        raise InvalidForm("Use 4,000 characters or fewer for the tasting notes.")
    origin = form.get("bean_origin", "").strip()
    if len(origin) > 120:
        raise InvalidForm("Use 120 characters or fewer for the origin.")
    return name, roaster, roast_date or None, roast_level, tasting_notes, origin


def save_bean(db, form, bean_id=None):
    values = validate_bean(form)
    with db:
        if bean_id is None:
            columns = ", ".join(BEAN_FIELDS)
            placeholders = ", ".join("?" for _ in BEAN_FIELDS)
            return db.execute(f"INSERT INTO beans ({columns}) VALUES ({placeholders})", values).lastrowid
        assignments = ", ".join(f"{key} = ?" for key in BEAN_FIELDS)
        db.execute(f"UPDATE beans SET {assignments} WHERE id = ?", (*values, bean_id))
        return bean_id


def validate_recipe_settings(form):
    method = form.get("method")
    if method not in METHODS:
        raise InvalidForm("Choose a brewing method.")

    values = {
        "method": method,
        "grinder": form.get("grinder", "").strip(),
        "dripper": form.get("dripper", "").strip() if method == "pour-over" else "",
    }
    ignored = "water_grams" if method == "espresso" else "yield_grams"
    for key, label in NUMBERS.items():
        values[key] = None if key == ignored else _number(form.get(key, "").strip(), label)
    return values


def validate_brew(form, db, *, retained_bean_id=None):
    bean_id = form.get("bean_id", "")
    if not bean_id.isascii() or not bean_id.isdecimal() or not db.execute(
        "SELECT 1 FROM beans WHERE id = ? AND (archived = 0 OR id = ?)", (bean_id, retained_bean_id)
    ).fetchone():
        raise InvalidForm("Choose a bean for this brew.")
    values = validate_recipe_settings(form)
    timestamp = form.get("brewed_at", "")
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", timestamp):
            raise ValueError()
        local_time = datetime.fromisoformat(timestamp)
        utc_time = local_time.astimezone(timezone.utc)
        if utc_time.astimezone().replace(tzinfo=None) != local_time:
            raise ValueError()
    except (ValueError, OverflowError, OSError):
        raise InvalidForm("Choose a valid local date and time.") from None

    impression = form.get("impression", "")
    if impression and impression not in IMPRESSIONS:
        raise InvalidForm("Choose an available tasting impression.")

    grinder_used = form.get("grinder_used", "").strip()
    if len(grinder_used) > GRINDER_NAME_LIMIT:
        raise InvalidForm(f"Use {GRINDER_NAME_LIMIT} characters or fewer for the grinder name.")

    values.update(
        bean_id=int(bean_id),
        brewed_at=utc_time.isoformat(timespec="minutes"),
        grinder_used=grinder_used,
        impression=impression,
        notes=form.get("notes", "").strip(),
    )
    for key in ATTRIBUTES:
        rating = form.get(key, "")
        if rating and rating not in ("1", "2", "3", "4", "5"):
            raise InvalidForm(f"{key.title()} must be between 1 and 5.")
        values[key] = int(rating) if rating else None
    return values


def bean_rows(db, *, include_archived=False, retained_bean_id=None):
    return db.execute(
        "SELECT * FROM beans WHERE archived = 0 OR ? OR id = ? ORDER BY name COLLATE NOCASE, id",
        (include_archived, retained_bean_id),
    ).fetchall()


def brew_rows(db, *, bean_id=None, method=None):
    return db.execute(
        BREW_SELECT + """
        WHERE (? IS NULL OR brews.bean_id = ?) AND (? IS NULL OR method = ?)
        ORDER BY brewed_at DESC, brews.id DESC
        """,
        (bean_id, bean_id, method, method),
    ).fetchall()


def get_brew(db, brew_id):
    return db.execute(BREW_SELECT + " WHERE brews.id = ?", (brew_id,)).fetchone()


def save_brew(db, values, brew_id=None):
    parameters = tuple(values[key] for key in BREW_FIELDS)
    if brew_id is None:
        columns = ", ".join(BREW_FIELDS)
        placeholders = ", ".join("?" for _ in BREW_FIELDS)
        return db.execute(f"INSERT INTO brews ({columns}) VALUES ({placeholders})", parameters).lastrowid
    assignments = ", ".join(f"{key} = ?" for key in BREW_FIELDS)
    db.execute(f"UPDATE brews SET {assignments} WHERE id = ?", (*parameters, brew_id))
    return brew_id


def recipe_rows(db):
    return db.execute(RECIPE_SELECT + " ORDER BY recipes.name COLLATE NOCASE, recipes.id").fetchall()


def get_recipe(db, recipe_id):
    return db.execute(RECIPE_SELECT + " WHERE recipes.id = ?", (recipe_id,)).fetchone()


def recipe_steps(db, recipe_id):
    return db.execute(
        "SELECT title, instructions, start_seconds, water_grams FROM recipe_steps WHERE recipe_id = ? ORDER BY position",
        (recipe_id,),
    ).fetchall()


def step_draft(fields):
    columns = (fields.get(name, ()) for name in STEP_INPUTS)
    return [dict(zip(STEP_FIELDS, row)) for row in zip_longest(*columns, fillvalue="")]


def validate_pour_over(form, steps):
    ratio_text = form.get("water_ratio", "").strip()
    if ":" in ratio_text:
        coffee, _, water = ratio_text.partition(":")
        water = _number(water.strip(), "Water in the ratio")
        coffee = _number(coffee.strip(), "Coffee in the ratio")
        ratio = brew_ratio(coffee, water)
        if ratio is None:
            raise InvalidForm("Enter a positive coffee-to-water ratio, such as 1:15.")
    else:
        ratio = _number(ratio_text, "Coffee-to-water ratio")
    grind_size = form.get("grind_size", "")
    if grind_size and grind_size not in GRIND_SIZES:
        raise InvalidForm("Choose an available grind size.")

    if len(steps) > MAX_STEPS:
        raise InvalidForm(f"Use {MAX_STEPS} steps or fewer.")
    validated = []
    for number, row in enumerate(steps, start=1):
        values = {key: value.strip() for key, value in row.items()}
        if not any(values.values()):
            continue
        start = values["start_seconds"]
        if start and not re.fullmatch(r"[0-9]{1,9}", start):
            raise InvalidForm(f"Step {number} start time must be a whole number of seconds, starting at zero.")
        water = _number(values["water_grams"], f"Step {number} water")
        validated.append((values["title"], values["instructions"], int(start) if start else None, water))
    return ratio, grind_size, validated


def save_pour_over(db, recipe_id, details):
    db.execute("DELETE FROM pour_over_settings WHERE recipe_id = ?", (recipe_id,))
    if details is not None:
        ratio, grind_size, steps = details
        db.execute(
            "INSERT INTO pour_over_settings (recipe_id, water_ratio, grind_size) VALUES (?, ?, ?)",
            (recipe_id, ratio, grind_size),
        )
        db.executemany(
            "INSERT INTO recipe_steps (recipe_id, position, title, instructions, start_seconds, water_grams) VALUES (?, ?, ?, ?, ?, ?)",
            ((recipe_id, position, *row) for position, row in enumerate(steps)),
        )


def save_recipe(db, settings, name, recipe_id=None):
    name = name.strip()
    if not name:
        raise InvalidForm("Enter a name for this recipe.")
    if len(name) > RECIPE_NAME_LIMIT:
        raise InvalidForm(f"Use {RECIPE_NAME_LIMIT} characters or fewer for the recipe name.")
    fields = ("name", *RECIPE_FIELDS)
    parameters = (name, *(settings[key] for key in RECIPE_FIELDS))
    if recipe_id is not None:
        assignments = ", ".join(f"{key} = ?" for key in fields)
        db.execute(f"UPDATE recipes SET {assignments} WHERE id = ?", (*parameters, recipe_id))
        return recipe_id
    columns = ", ".join(fields)
    placeholders = ", ".join("?" for _ in parameters)
    return db.execute(f"INSERT INTO recipes ({columns}) VALUES ({placeholders})", parameters).lastrowid


def recipe_form_values(recipe):
    values = {key: "" if recipe[key] is None else str(recipe[key]) for key in RECIPE_FIELDS}
    stored_ratio = recipe["water_ratio"]
    ratio = f"1:{str(stored_ratio).removesuffix('.0')}" if stored_ratio is not None else ""
    return dict(values, recipe_name=recipe["name"], water_ratio=ratio, grind_size=recipe["grind_size"] or "")


def recipe_water_grams(recipe, steps=()):
    water = recipe["water_grams"]
    if water is not None or recipe["method"] != "pour-over":
        return water
    if recipe["dose"] and recipe["water_ratio"]:
        calculated = recipe["dose"] * recipe["water_ratio"]
        if math.isfinite(calculated) and calculated > 0:
            return calculated
    step_water = sum(step["water_grams"] or 0 for step in steps)
    return step_water if math.isfinite(step_water) and step_water > 0 else None


def recipe_scale_ratio(recipe, steps=()):
    if recipe["method"] != "pour-over":
        return None
    return recipe["water_ratio"] or brew_ratio(recipe["dose"], recipe_water_grams(recipe, steps))


def scale_recipe(recipe, steps, scale_by, amount):
    ratio = recipe_scale_ratio(recipe, steps)
    if ratio is None:
        raise InvalidForm("Add a coffee-to-water ratio in Edit recipe to scale this recipe.")
    if scale_by not in ("coffee", "water"):
        raise InvalidForm("Choose whether to scale by coffee or water.")
    grams = _number(amount.strip(), "Amount")
    if grams is None:
        raise InvalidForm("Enter the amount in grams.")
    dose, water = (grams, grams * ratio) if scale_by == "coffee" else (grams / ratio, grams)
    if not math.isfinite(dose) or not math.isfinite(water) or dose <= 0 or water <= 0:
        raise InvalidForm("Choose an amount that gives a valid coffee dose and water weight.")

    reference_water = recipe_water_grams(recipe, steps)
    scaled_steps = []
    for step in steps:
        step_water = step["water_grams"]
        if step_water is not None:
            if not reference_water:
                raise InvalidForm("Enter a total water weight in Edit recipe to scale the pours.")
            step_water = step_water / reference_water * water
            if not math.isfinite(step_water) or step_water <= 0:
                raise InvalidForm("Choose a batch amount that gives valid water weights for the steps.")
        scaled_steps.append(dict(step, water_grams=step_water))
    return dict(recipe, dose=dose, water_grams=water, water_ratio=ratio), scaled_steps


def brew_from_recipe(recipe, steps=()):
    values = form_values()
    values.update({key: "" if recipe[key] is None else str(recipe[key]) for key in RECIPE_FIELDS})
    if recipe["method"] == "pour-over":
        values["grinder"] = values["grinder"] or recipe["grind_size"] or ""
        if not values["water_grams"]:
            water = recipe_water_grams(recipe, steps)
            if water is not None:
                values["water_grams"] = format(water, ".12g")
    return values


def form_values(brew=None, *, repeat=False):
    values = {key: "" for key in BREW_FIELDS}
    if brew is not None:
        fields = BREW_SETUP_FIELDS if repeat else BREW_FIELDS
        values.update({key: "" if brew[key] is None else str(brew[key]) for key in fields})
    if brew is None or repeat:
        values["brewed_at"] = datetime.now().isoformat(timespec="minutes")
    else:
        values["brewed_at"] = local_datetime(brew["brewed_at"]).isoformat(timespec="minutes")[:16]
    return values
