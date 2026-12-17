"""Run Dialed In locally with python3 app.py."""

import argparse
import re
import secrets
import sqlite3
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlencode
from wsgiref.simple_server import make_server

import views
from journal import (
    BEAN_FIELDS, MAX_STEPS, METHODS, STEP_INPUTS, InvalidForm,
    bean_rows, brew_from_recipe, brew_rows, connect, form_values, get_brew,
    get_recipe, group_by_day, initialize_schema, recipe_form_values, recipe_rows, recipe_steps,
    save_bean, save_brew, save_pour_over, save_recipe, scale_recipe, step_draft,
    validate_brew, validate_pour_over, validate_recipe_settings,
)

ROOT = Path(__file__).resolve().parent
STATIC_TYPES = {
    "/static/coffee-bean.svg": "image/svg+xml",
    "/static/coffee-branch.webp": "image/webp",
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


def form_fields(text, *, step_inputs=()):
    fields = parse_qs(text, keep_blank_values=True, max_num_fields=60 + MAX_STEPS * len(step_inputs))
    return {key: values if key in step_inputs else values[-1] for key, values in fields.items()}


class JournalApp:
    def __init__(self, database):
        self.database = Path(database)
        self.database.parent.mkdir(parents=True, exist_ok=True)
        self.token = secrets.token_urlsafe(32)
        with connect(self.database) as db:
            initialize_schema(db)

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
                fields = form_fields(environ["wsgi.input"].read(length).decode("utf-8"), step_inputs=STEP_INPUTS)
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
            beans = bean_rows(db, include_archived=True)
            bean_id = query.get("bean", "")
            selected_bean = next((bean for bean in beans if str(bean["id"]) == bean_id), None)
            bean_id = str(selected_bean["id"]) if selected_bean is not None else ""
            removed_bean = selected_bean["name"] if selected_bean is not None and selected_bean["archived"] else ""
            method = query.get("method", "")
            if method not in METHODS:
                method = ""
            groups = group_by_day(brew_rows(db, bean_id=bean_id or None, method=method or None))
            return Response(views.history(groups, beans, bean_id, method, removed_bean=removed_bean))
        if path == "/beans":
            return Response(views.beans_page(bean_rows(db)))
        if path == "/beans/new":
            return Response(views.bean_form({}, self.token))
        if path == "/recipes":
            return Response(views.recipes_page(recipe_rows(db)))
        if path == "/recipes/new":
            return Response(views.recipe_form({}, self.token))
        if path == "/brews/new":
            return Response(views.brew_form(form_values(), bean_rows(db), self.token))

        bean_match = re.fullmatch(r"/beans/([0-9]{1,18})(?:/(edit))?", path)
        if bean_match:
            bean_id = int(bean_match[1])
            bean = db.execute("SELECT * FROM beans WHERE id = ?", (bean_id,)).fetchone()
            if bean is not None:
                if bean_match[2] == "edit":
                    values = {f"bean_{key}": bean[key] or "" for key in BEAN_FIELDS}
                    return Response(views.bean_form(values, self.token, bean_id=bean_id))
                return Response(views.bean_detail(bean, group_by_day(brew_rows(db, bean_id=bean_id)), self.token))

        recipe_match = re.fullmatch(r"/recipes/([0-9]{1,18})(?:/(brew|edit))?", path)
        if recipe_match:
            recipe = get_recipe(db, int(recipe_match[1]))
            if recipe is None:
                return self.not_found()
            steps = recipe_steps(db, recipe["id"])
            if recipe_match[2] == "edit":
                return Response(views.recipe_form(
                    recipe_form_values(recipe), self.token, recipe_id=recipe["id"], steps=steps,
                ))
            scale_by = query.get("scale_by", "coffee")
            amount = query.get("amount", "")
            scale_query = ""
            if "amount" in query:
                try:
                    recipe, steps = scale_recipe(recipe, steps, scale_by, amount)
                except InvalidForm as error:
                    return Response(views.recipe_detail(
                        recipe, self.token, str(error), steps=steps, scale_by=scale_by, amount=amount,
                    ), "422 Unprocessable Content")
                scale_query = "?" + urlencode({"scale_by": scale_by, "amount": amount.strip()})
            if recipe_match[2] == "brew":
                return Response(views.brew_form(
                    brew_from_recipe(recipe, steps), bean_rows(db), self.token, recipe_id=recipe["id"],
                    recipe_query=scale_query,
                ))
            return Response(views.recipe_detail(
                recipe, self.token, steps=steps, scale_by=scale_by, amount=amount, scale_query=scale_query,
            ))

        brew_match = re.fullmatch(r"/brews/([0-9]{1,18})(?:/(edit|repeat|save-recipe))?", path)
        if brew_match:
            brew = get_brew(db, int(brew_match[1]))
            if brew is not None:
                mode = brew_match[2]
                if mode is None:
                    return Response(views.brew_detail(brew, self.token))
                if mode == "save-recipe":
                    name = f"{METHODS[brew['method']]} recipe"
                    return Response(views.save_recipe_form(brew, name, self.token))
                editing = mode == "edit"
                values = form_values(brew, repeat=not editing)
                retained_bean_id = brew["bean_id"] if editing else None
                if not editing and brew["bean_archived"]:
                    values["bean_id"] = ""
                return Response(views.brew_form(
                    values, bean_rows(db, retained_bean_id=retained_bean_id), self.token,
                    brew_id=brew["id"] if editing else None,
                ))
        return self.not_found()

    def post(self, db, path, fields):
        if path == "/beans/new":
            return self.save_bean_form(db, fields)
        if path == "/brews/new":
            return self.save_form(db, fields)
        if path == "/recipes/new":
            return self.save_recipe_draft(db, fields)

        bean_match = re.fullmatch(r"/beans/([0-9]{1,18})/(edit|remove|restore)", path)
        if bean_match:
            bean_id = int(bean_match[1])
            bean = db.execute("SELECT * FROM beans WHERE id = ?", (bean_id,)).fetchone()
            if bean is None:
                return self.not_found()
            action = bean_match[2]
            if action == "edit":
                return self.save_bean_form(db, fields, bean_id=bean_id)
            try:
                with db:
                    db.execute("UPDATE beans SET archived = ? WHERE id = ?", (action == "remove", bean_id))
            except sqlite3.Error:
                error = f"Could not {action} this bean. Please try again."
                groups = group_by_day(brew_rows(db, bean_id=bean_id))
                return Response(views.bean_detail(bean, groups, self.token, error), "503 Service Unavailable")
            return Response.redirect(f"/beans/{bean_id}")

        recipe_match = re.fullmatch(r"/recipes/([0-9]{1,18})/(brew|edit|delete)", path)
        if recipe_match:
            recipe_id = int(recipe_match[1])
            if recipe_match[2] == "brew":
                return self.save_form(db, fields, recipe_id=recipe_id)
            recipe = get_recipe(db, recipe_id)
            if recipe is None:
                return self.not_found()
            if recipe_match[2] == "edit":
                return self.save_recipe_draft(db, fields, recipe_id=recipe_id)
            try:
                with db:
                    db.execute("DELETE FROM recipes WHERE id = ?", (recipe_id,))
            except sqlite3.Error:
                error = "Could not delete this recipe. Please try again."
                steps = recipe_steps(db, recipe_id)
                return Response(views.recipe_detail(recipe, self.token, error, steps=steps), "503 Service Unavailable")
            return Response.redirect("/recipes")

        brew_match = re.fullmatch(r"/brews/([0-9]{1,18})/(edit|delete|save-recipe)", path)
        if brew_match:
            brew = get_brew(db, int(brew_match[1]))
            if brew is None:
                return self.not_found()
            if brew_match[2] == "edit":
                return self.save_form(db, fields, brew)
            if brew_match[2] == "save-recipe":
                return self.save_recipe_form(db, brew, fields)
            try:
                with db:
                    db.execute("DELETE FROM brews WHERE id = ?", (brew["id"],))
            except sqlite3.Error:
                return Response(views.brew_detail(brew, self.token, "Could not delete this brew. Please try again."), "503 Service Unavailable")
            return Response.redirect("/history")
        return self.not_found()

    def save_recipe_form(self, db, brew, fields):
        name = fields.get("recipe_name", "")
        try:
            with db:
                recipe_id = save_recipe(db, brew, name)
        except InvalidForm as error:
            return Response(views.save_recipe_form(brew, name, self.token, str(error)), "422 Unprocessable Content")
        except sqlite3.Error:
            error = "Could not save this recipe. Please try again."
            return Response(views.save_recipe_form(brew, name, self.token, error), "503 Service Unavailable")
        return Response.redirect(f"/recipes/{recipe_id}")

    def save_recipe_draft(self, db, fields, *, recipe_id=None):
        steps = step_draft(fields)
        try:
            with db:
                settings = validate_recipe_settings(fields)
                details = validate_pour_over(fields, steps) if settings["method"] == "pour-over" else None
                saved_id = save_recipe(db, settings, fields.get("recipe_name", ""), recipe_id)
                save_pour_over(db, saved_id, details)
        except InvalidForm as error:
            form = views.recipe_form(fields, self.token, recipe_id=recipe_id, steps=steps, error=str(error))
            return Response(form, "422 Unprocessable Content")
        except sqlite3.Error:
            error = "Could not save this recipe. Your draft is still here. Please try again."
            form = views.recipe_form(fields, self.token, recipe_id=recipe_id, steps=steps, error=error)
            return Response(form, "503 Service Unavailable")
        return Response.redirect(f"/recipes/{saved_id}")

    def save_form(self, db, fields, brew=None, *, recipe_id=None):
        adding = fields.get("action") == "add-bean"
        brew_id = brew["id"] if brew is not None else None
        retained_bean_id = brew["bean_id"] if brew is not None else None
        if brew is not None and brew["bean_archived"] and fields.get("bean_id") == "keep":
            fields["bean_id"] = str(retained_bean_id)
        beans = bean_rows(db, retained_bean_id=retained_bean_id)
        try:
            if adding:
                self.add_and_select_bean(db, fields)
            else:
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    values = validate_brew(fields, db, retained_bean_id=retained_bean_id)
                    saved_id = save_brew(db, values, brew_id)
                return Response.redirect(f"/brews/{saved_id}")
        except InvalidForm as error:
            return Response(views.brew_form(fields, beans, self.token, brew_id=brew_id, recipe_id=recipe_id, error=str(error), adding=adding), "422 Unprocessable Content")
        except sqlite3.Error:
            item = "bean" if adding else "brew"
            error = f"Could not save this {item}. Your draft is still here. Please try again."
            return Response(views.brew_form(fields, beans, self.token, brew_id=brew_id, recipe_id=recipe_id, error=error, adding=adding), "503 Service Unavailable")
        beans = bean_rows(db, retained_bean_id=retained_bean_id)
        return Response(views.brew_form(fields, beans, self.token, brew_id=brew_id, recipe_id=recipe_id))

    def add_and_select_bean(self, db, fields):
        fields["bean_id"] = str(save_bean(db, fields))
        for key in BEAN_FIELDS:
            fields.pop(f"bean_{key}", None)

    def save_bean_form(self, db, fields, *, bean_id=None):
        try:
            saved_id = save_bean(db, fields, bean_id)
        except InvalidForm as error:
            return Response(views.bean_form(fields, self.token, str(error), bean_id=bean_id), "422 Unprocessable Content")
        except sqlite3.Error:
            error = "Could not save this bean. Please try again."
            return Response(views.bean_form(fields, self.token, error, bean_id=bean_id), "503 Service Unavailable")
        return Response.redirect(f"/beans/{saved_id}")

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
