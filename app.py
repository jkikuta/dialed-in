"""Run Dialed In locally with python3 app.py."""

import argparse
import re
import secrets
import sqlite3
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs
from wsgiref.simple_server import make_server

import views
from journal import (
    METHODS, SCHEMA, InvalidForm, bean_rows, brew_rows, connect, form_values,
    get_brew, group_by_day, save_brew, validate_bean, validate_brew,
)

ROOT = Path(__file__).resolve().parent
STATIC_TYPES = {
    "/static/journal.css": "text/css; charset=utf-8",
    "/static/journal.js": "text/javascript; charset=utf-8",
}


class Response:
    def __init__(self, body="", status="200 OK", *, location=None, content_type="text/html; charset=utf-8"):
        self.body = body.encode("utf-8") if isinstance(body, str) else body
        self.status = status
        self.headers = [
            ("Content-Type", content_type),
            ("Content-Length", str(len(self.body))),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
            ("Content-Security-Policy", "default-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"),
        ]
        if location:
            self.headers.append(("Location", location))

    @classmethod
    def redirect(cls, location):
        return cls(status="303 See Other", location=location)


def error_page(status, title, detail):
    return Response(
        views.layout(title, "", views.header(title) + views.empty(detail, views.link("Go to Today", "/"))),
        status,
    )


def form_fields(text):
    return {key: values[-1] for key, values in parse_qs(text, keep_blank_values=True, max_num_fields=60).items()}


class JournalApp:
    def __init__(self, database):
        self.database = Path(database)
        self.database.parent.mkdir(parents=True, exist_ok=True)
        self.token = secrets.token_urlsafe(32)
        with connect(self.database) as db:
            db.executescript(SCHEMA)

    def __call__(self, environ, start_response):
        try:
            response = self.handle(environ)
        except sqlite3.Error:
            response = error_page("503 Service Unavailable", "Journal unavailable", "The journal database could not be opened or read. Try again.")
        start_response(response.status, response.headers)
        return [response.body]

    def handle(self, environ):
        if environ.get("HTTP_HOST", "").split(":")[0] not in ("localhost", "127.0.0.1"):
            return error_page("400 Bad Request", "Invalid address", "Open the journal at localhost or 127.0.0.1.")
        request_method = environ["REQUEST_METHOD"]
        path = environ["PATH_INFO"]

        if request_method == "GET":
            if path in STATIC_TYPES:
                return Response((ROOT / path.lstrip("/")).read_bytes(), content_type=STATIC_TYPES[path])
            try:
                query = form_fields(environ.get("QUERY_STRING", ""))
            except ValueError:
                return error_page("400 Bad Request", "Invalid request", "Check the address and try again.")
            with connect(self.database) as db:
                return self.get(db, path, query)

        if request_method == "POST":
            try:
                length = int(environ.get("CONTENT_LENGTH", ""))
                if not 0 <= length <= 131_072:
                    raise ValueError()
                fields = form_fields(environ["wsgi.input"].read(length).decode("utf-8"))
            except (ValueError, UnicodeError):
                return error_page("400 Bad Request", "Invalid form", "Check the entry and try again.")
            token = fields.get("token", "")
            if not secrets.compare_digest(token.encode("utf-8"), self.token.encode("utf-8")):
                return error_page("403 Forbidden", "Form expired", "Go back to the form, copy any unsaved notes, and reload it.")
            with connect(self.database) as db:
                return self.post(db, path, fields)

        return error_page("405 Method Not Allowed", "Unsupported request", "Open the journal in your browser.")

    def get(self, db, path, query):
        if path == "/":
            day = date.today()
            groups = dict(group_by_day(brew_rows(db)))
            return Response(views.today(groups.get(day, []), day))
        if path == "/history":
            beans = bean_rows(db)
            bean_id = query.get("bean", "")
            if bean_id not in {str(bean["id"]) for bean in beans}:
                bean_id = ""
            method = query.get("method", "")
            if method not in METHODS:
                method = ""
            groups = group_by_day(brew_rows(db, bean_id=bean_id or None, method=method or None))
            return Response(views.history(groups, beans, bean_id, method))
        if path == "/beans":
            return Response(views.beans_page(bean_rows(db)))
        if path == "/beans/new":
            return Response(views.bean_form({}, self.token))
        if path == "/brews/new":
            return Response(views.brew_form(form_values(), bean_rows(db), self.token))

        bean_match = re.fullmatch(r"/beans/([0-9]{1,18})", path)
        if bean_match:
            bean_id = int(bean_match[1])
            bean = db.execute("SELECT * FROM beans WHERE id = ?", (bean_id,)).fetchone()
            if bean is not None:
                return Response(views.bean_detail(bean, group_by_day(brew_rows(db, bean_id=bean_id))))

        brew_match = re.fullmatch(r"/brews/([0-9]{1,18})(?:/(edit|repeat))?", path)
        if brew_match:
            brew = get_brew(db, int(brew_match[1]))
            if brew is not None:
                mode = brew_match[2]
                if mode is None:
                    return Response(views.brew_detail(brew, self.token))
                return Response(views.brew_form(
                    form_values(brew, repeat=mode == "repeat"), bean_rows(db), self.token,
                    brew_id=brew["id"] if mode == "edit" else None,
                ))
        return self.not_found()

    def post(self, db, path, fields):
        if path == "/beans/new":
            try:
                bean_id = self.add_bean(db, fields)
            except InvalidForm as error:
                return Response(views.bean_form(fields, self.token, str(error)), "422 Unprocessable Content")
            except sqlite3.Error:
                return Response(views.bean_form(fields, self.token, "Could not save this bean. Please try again."), "503 Service Unavailable")
            return Response.redirect(f"/beans/{bean_id}")
        if path == "/brews/new":
            return self.save_form(db, fields)

        brew_match = re.fullmatch(r"/brews/([0-9]{1,18})/(edit|delete)", path)
        if brew_match:
            brew = get_brew(db, int(brew_match[1]))
            if brew is None:
                return self.not_found()
            if brew_match[2] == "edit":
                return self.save_form(db, fields, brew["id"])
            try:
                with db:
                    db.execute("DELETE FROM brews WHERE id = ?", (brew["id"],))
            except sqlite3.Error:
                return Response(views.brew_detail(brew, self.token, "Could not delete this brew. Please try again."), "503 Service Unavailable")
            return Response.redirect("/history")
        return self.not_found()

    def save_form(self, db, fields, brew_id=None):
        adding = fields.get("action") == "add-bean"
        beans = bean_rows(db)
        try:
            if adding:
                fields["bean_id"] = str(self.add_bean(db, fields))
                for key in ("bean_name", "bean_roaster", "bean_roast_date"):
                    fields.pop(key, None)
            else:
                with db:
                    saved_id = save_brew(db, validate_brew(fields, db), brew_id)
                return Response.redirect(f"/brews/{saved_id}")
        except InvalidForm as error:
            return Response(views.brew_form(fields, beans, self.token, brew_id=brew_id, error=str(error), adding=adding), "422 Unprocessable Content")
        except sqlite3.Error:
            item = "bean" if adding else "brew"
            error = f"Could not save this {item}. Your draft is still here. Please try again."
            return Response(views.brew_form(fields, beans, self.token, brew_id=brew_id, error=error, adding=adding), "503 Service Unavailable")
        return Response(views.brew_form(fields, bean_rows(db), self.token, brew_id=brew_id))

    @staticmethod
    def add_bean(db, fields):
        values = validate_bean(fields)
        with db:
            return db.execute("INSERT INTO beans (name, roaster, roast_date) VALUES (?, ?, ?)", values).lastrowid

    @staticmethod
    def not_found():
        return error_page("404 Not Found", "Entry not found", "This page may have moved or the entry was deleted.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--database", type=Path, default=ROOT / "data" / "journal.sqlite3")
    args = parser.parse_args()
    try:
        with make_server("127.0.0.1", args.port, JournalApp(args.database)) as server:
            print(f"Dialed In is running at http://127.0.0.1:{server.server_port}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except (OSError, sqlite3.Error) as error:
        parser.exit(1, f"Could not start Dialed In. {error}\n")


if __name__ == "__main__":
    main()
