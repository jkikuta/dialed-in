"""SQLite storage and brew validation for the coffee journal."""

import math
import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone

METHODS = {"espresso": "Espresso", "pour-over": "Pour-over"}
IMPRESSIONS = ("Too sour", "Too bitter", "Balanced", "Mixed or unsure")
ATTRIBUTES = tuple(name.lower() for name in ("Aroma", "Acidity", "Sweetness", "Body", "Finish"))
NUMBERS = {
    "dose": "Coffee dose",
    "duration": "Brew duration",
    "temperature": "Water temperature",
    "yield_grams": "Beverage yield",
    "water_grams": "Water poured",
}
BREW_FIELDS = (
    "bean_id", "method", "brewed_at", "dose", "grinder", "duration", "temperature",
    "yield_grams", "water_grams", "dripper", "impression", "notes", *ATTRIBUTES,
)
SCHEMA = """
CREATE TABLE IF NOT EXISTS beans (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    roaster TEXT NOT NULL DEFAULT '',
    roast_date TEXT
);
CREATE TABLE IF NOT EXISTS brews (
    id INTEGER PRIMARY KEY,
    bean_id INTEGER NOT NULL REFERENCES beans(id),
    method TEXT NOT NULL CHECK (method IN ('espresso', 'pour-over')),
    brewed_at TEXT NOT NULL,
    dose REAL,
    grinder TEXT NOT NULL DEFAULT '',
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
"""
BREW_SELECT = """
SELECT brews.*, beans.name AS bean_name, beans.roaster
FROM brews JOIN beans ON brews.bean_id = beans.id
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
    return name, roaster, roast_date or None


def validate_brew(form, db):
    bean_id = form.get("bean_id", "")
    if not bean_id.isascii() or not bean_id.isdecimal() or not db.execute(
        "SELECT 1 FROM beans WHERE id = ?", (bean_id,)
    ).fetchone():
        raise InvalidForm("Choose a bean for this brew.")
    method = form.get("method")
    if method not in METHODS:
        raise InvalidForm("Choose a brewing method.")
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

    values = {
        "bean_id": int(bean_id),
        "method": method,
        "brewed_at": utc_time.isoformat(timespec="minutes"),
        "grinder": form.get("grinder", "").strip(),
        "impression": impression,
        "notes": form.get("notes", "").strip(),
        "dripper": form.get("dripper", "").strip() if method == "pour-over" else "",
    }
    ignored = "water_grams" if method == "espresso" else "yield_grams"
    for key, label in NUMBERS.items():
        values[key] = None if key == ignored else _number(form.get(key, "").strip(), label)
    for key in ATTRIBUTES:
        rating = form.get(key, "")
        if rating and rating not in ("1", "2", "3", "4", "5"):
            raise InvalidForm(f"{key.title()} must be between 1 and 5.")
        values[key] = int(rating) if rating else None
    return values


def bean_rows(db):
    return db.execute("SELECT * FROM beans ORDER BY name COLLATE NOCASE, id").fetchall()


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


def form_values(brew=None, *, repeat=False):
    if brew is None:
        values = {key: "" for key in BREW_FIELDS}
    else:
        values = {key: "" if brew[key] is None else str(brew[key]) for key in BREW_FIELDS}
    if brew is None or repeat:
        values["brewed_at"] = datetime.now().isoformat(timespec="minutes")
        for key in ("impression", "notes", *ATTRIBUTES):
            values[key] = ""
    else:
        values["brewed_at"] = local_datetime(brew["brewed_at"]).isoformat(timespec="minutes")[:16]
    return values
