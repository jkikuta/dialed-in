"""Server-rendered pages for the coffee journal."""

from datetime import date
from html import escape
from math import isfinite

from journal import (
    ATTRIBUTES, GRIND_SIZES, GRINDER_NAME_LIMIT, IMPRESSIONS, MAX_STEPS, METHODS, RECIPE_NAME_LIMIT, ROAST_LEVELS,
    brew_ratio, local_datetime, recipe_scale_ratio, recipe_water_grams,
)

FLAVOR_DESCRIPTIONS = {
    "aroma": "What you smell before and during a sip.",
    "acidity": "How bright, crisp, or tart the coffee tastes.",
    "sweetness": "How sweet the coffee seems as you sip.",
    "body": "How light or full the coffee feels in your mouth.",
    "finish": "The flavors that linger after you swallow.",
}


def h(value):
    return escape(str(value), quote=True)


def date_label(day, *, weekday=False):
    if weekday:
        return f"{day:%A, %B} {day.day}, {day.year}"
    return f"{day:%B} {day.day}, {day.year}"


def time_label(brew):
    return local_datetime(brew["brewed_at"]).strftime("%I:%M %p").lstrip("0")


def layout(title, section, content, *, spread=False):
    navigation = []
    for label, url in (("Today", "/"), ("Journal", "/history"), ("Recipes", "/recipes"), ("Beans", "/beans")):
        current = ' aria-current="page"' if label == section else ""
        navigation.append(f'<a href="{url}"{current}>{label}</a>')
    notebook_class = "notebook notebook-spread" if spread else "notebook"
    facing_page = ""
    if spread:
        facing_page = """<div class="facing-page" aria-hidden="true">
            <img src="/static/coffee-branch.webp" alt="" width="768" height="768" loading="lazy">
        </div>"""
    return f"""<!doctype html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="theme-color" content="#e9ddc9">
    <title>{h(title)} · Dialed In</title>
    <link rel="icon" href="/static/coffee-bean.svg" type="image/svg+xml">
    <link rel="stylesheet" href="/static/journal.css">
    <script src="/static/journal.js" defer></script>
</head>
<body>
    <a class="skip-link" href="#main">Skip to content</a>
    <div class="journal-shell">
        <header class="masthead">
            <a class="brand" href="/"><img class="brand-mark" src="/static/coffee-bean.svg" alt="" width="32" height="32">Dialed In</a>
            <nav class="tabs" aria-label="Main navigation">{''.join(navigation)}</nav>
        </header>
        <main id="main" class="{notebook_class}" tabindex="-1">
            <div class="notebook-page">{content}</div>
            {facing_page}
        </main>
    </div>
</body>
</html>"""


def header(title, subtitle="", action="", back=""):
    sub = f'<p class="page-meta">{h(subtitle)}</p>' if subtitle else ""
    return f"""<header class="page-header">
        <div>{back}<h1>{h(title)}</h1>{sub}</div>
        {action}
    </header>"""


def link(text, url, *, style="primary"):
    return f'<a class="button {style}" href="{h(url)}">{h(text)}</a>'


def back_link(text, url):
    return f'<a class="back" href="{h(url)}"><span aria-hidden="true">←</span> {h(text)}</a>'


def message(text):
    return f'<p class="error" role="alert">{h(text)}</p>' if text else ""


def empty(text, action=""):
    return f'<div class="empty"><p>{h(text)}</p>{action}</div>'


def option(value, label, selected):
    marked = " selected" if str(value) == str(selected) else ""
    return f'<option value="{h(value)}"{marked}>{h(label)}</option>'


def method_options(current, prompt):
    return option("", prompt, current) + "".join(
        option(key, label, current) for key, label in METHODS.items()
    )


def bean_options(beans, current, prompt):
    options = [option("", prompt, current)]
    for bean in beans:
        if bean["archived"]:
            continue
        labels = [bean["name"]]
        if bean["roaster"]:
            labels.append(bean["roaster"])
        options.append(option(bean["id"], " · ".join(labels), current))
    return "".join(options)


def input_field(label, name, values, *, kind="text", attrs=""):
    return f"""<label for="{name}">{label}
        <input id="{name}" name="{name}" type="{kind}" value="{h(values.get(name, ''))}" {attrs}>
    </label>"""


def brew_output(brew):
    return brew["yield_grams"] if brew["method"] == "espresso" else brew["water_grams"]


def ratio_label(ratio):
    return f"1 : {ratio:.4g}" if ratio is not None else ""


def brew_list(brews):
    rows = []
    for brew in brews:
        ratio = ratio_label(brew_ratio(brew["dose"], brew_output(brew)))
        ratio_text = f'<span class="ratio-small">{h(ratio)}</span>' if ratio else ""
        roaster = f'<span class="support">{h(brew["roaster"])}</span>' if brew["roaster"] else ""
        rows.append(f"""<li><a class="brew-row" href="/brews/{brew['id']}">
            <time datetime="{h(brew['brewed_at'])}">{h(time_label(brew))}</time>
            <span class="row-name"><strong>{h(brew['bean_name'])}</strong>{roaster}</span>
            <span class="method {h(brew['method'])}">{h(METHODS[brew['method']])}</span>
            {ratio_text}<span class="chevron" aria-hidden="true">›</span>
        </a></li>""")
    return f'<ul class="rows" role="list">{"".join(rows)}</ul>'


def day_sections(groups):
    return "".join(
        f'<section class="day"><h2><time datetime="{day.isoformat()}">'
        f'{h(date_label(day, weekday=True))}</time></h2>{brew_list(brews)}</section>'
        for day, brews in groups
    )


def today(brews, day):
    date_line = f'<p class="entry-date"><time datetime="{day.isoformat()}">{h(date_label(day, weekday=True))}</time></p>'
    title = header("Today", action=link("+ Log brew", "/brews/new"))
    entries = brew_list(brews) if brews else empty("No brews logged today.")
    return layout("Today", "Today", f'{date_line}{title}<div class="daily-log">{entries}</div>', spread=True)


def history(groups, beans, selected_bean, method, *, removed_bean=""):
    filters = f"""<form class="filters" action="/history" method="get">
        <label for="filter-bean">Bean
            <select id="filter-bean" name="bean">{bean_options(beans, selected_bean, 'All beans')}</select>
        </label>
        <label for="filter-method">Method
            <select id="filter-method" name="method">{method_options(method, 'All methods')}</select>
        </label>
        <button class="button secondary" type="submit">Filter</button>
        {link('Clear', '/history', style='quiet') if selected_bean or method else ''}
    </form>"""
    if removed_bean:
        filters += f'<p class="hint">Showing past brews for {h(removed_bean)}.</p>'
    entries = day_sections(groups) if groups else empty("No brews match these filters." if selected_bean or method else "No brews logged yet.")
    return layout("Journal", "Journal", header("Journal") + filters + entries)


def recipes_page(recipes):
    rows = []
    for recipe in recipes:
        description = METHODS[recipe["method"]]
        rows.append(f"""<li><a class="bean-row" href="/recipes/{recipe['id']}">
            <span class="row-name"><strong>{h(recipe['name'])}</strong><span class="support">{h(description)}</span></span>
            <span class="chevron" aria-hidden="true">›</span>
        </a></li>""")
    if rows:
        entries = f'<ul class="rows" role="list">{"".join(rows)}</ul>'
    else:
        entries = empty("No saved recipes yet.")
    title = header("Recipes", action=link("+ New recipe", "/recipes/new"))
    return layout("Recipes", "Recipes", title + entries)


def recipe_name_field(values):
    return input_field("Recipe name", "recipe_name", values, attrs=f'required maxlength="{RECIPE_NAME_LIMIT}"')


def recipe_step_row(step, number):
    title = step.get("title") or ""
    instructions = step.get("instructions") or ""
    start = step.get("start_seconds")
    water = step.get("water_grams")
    return f"""<fieldset class="brew-step" data-step>
        <legend>Step <span data-step-number>{number}</span></legend>
        <div class="field-grid">
            <label>Title <input name="step_title" value="{h(title)}" maxlength="120" placeholder="e.g. Bloom"></label>
            <label>Start time (s) <input name="step_start_seconds" type="number" min="0" step="1" value="{h(start if start is not None else '')}"></label>
            <label>Water for this step (g) <input name="step_water_grams" inputmode="decimal" value="{h(water if water is not None else '')}" maxlength="40"></label>
        </div>
        <p class="hint" hidden>Cumulative water <span data-step-total></span></p>
        <label>Instructions <textarea name="step_instructions" rows="2" maxlength="1000">{h(instructions)}</textarea></label>
        <button class="button quiet" type="button" data-remove-step aria-label="Remove step {number}">Remove step</button>
    </fieldset>"""


def recipe_form(values, token, *, recipe_id=None, steps=(), error=""):
    title = "New recipe" if recipe_id is None else "Edit recipe"
    url = "/recipes/new" if recipe_id is None else f"/recipes/{recipe_id}/edit"
    back = back_link("Recipes", "/recipes") if recipe_id is None else back_link("Recipe", f"/recipes/{recipe_id}")
    rows = "".join(recipe_step_row(dict(step), number) for number, step in enumerate(steps or ({},), start=1))
    form = f"""<form action="{url}" method="post" data-recipe-settings>
        <input type="hidden" name="token" value="{h(token)}">
        {message(error)}
        <section class="panel">
            <h2>Recipe details</h2>
            <div class="field-grid">
                {recipe_name_field(values)}
                {method_field(values)}
            </div>
        </section>
        {recipe_settings(values, saved_recipe=True)}
        <section class="panel" data-method="pour-over" data-recipe-steps data-max-steps="{MAX_STEPS}">
            <h2>Brew steps <span class="optional">Optional</span></h2>
            <p class="hint">Start times are seconds from the start of the brew. Water amounts are for each individual pour.</p>
            <div data-step-list>{rows}</div>
            <template data-step-template>{recipe_step_row({}, 1)}</template>
            <button class="button secondary" type="button" data-add-step>+ Add step</button>
        </section>
        <div class="form-actions"><button class="button primary">Save recipe</button></div>
    </form>"""
    return layout(title, "Recipes", header(title, back=back) + form)


def save_recipe_form(brew, name, token, error=""):
    brew_url = f"/brews/{brew['id']}"
    subtitle = METHODS[brew["method"]]
    content = header("Save as recipe", subtitle, back=back_link("Brew", brew_url))
    content += f"""<form class="panel" method="post" action="{brew_url}/save-recipe">
        <input type="hidden" name="token" value="{h(token)}">
        {message(error)}
        {recipe_name_field({'recipe_name': name})}
        <div class="form-actions"><button class="button primary">Save recipe</button></div>
    </form>"""
    return layout("Save as recipe", "Journal", content)


def bean_fields(values):
    roast_level = values.get("bean_roast_level", "")
    roast_options = option("", "Choose a roast level", roast_level) + "".join(
        option(level, level, roast_level) for level in ROAST_LEVELS
    )
    return f"""<div class="field-grid">
        {input_field('Bean name', 'bean_name', values, attrs='maxlength="120"')}
        {input_field('Roaster', 'bean_roaster', values, attrs='maxlength="120"')}
        {input_field('Origin', 'bean_origin', values, attrs='maxlength="120" placeholder="e.g. Huila, Colombia"')}
        {input_field('Roast date', 'bean_roast_date', values, kind='date')}
        <label for="bean_roast_level">Roast level
            <select id="bean_roast_level" name="bean_roast_level">{roast_options}</select>
        </label>
        <label class="bean-tasting-notes" for="bean_tasting_notes">Tasting notes
            <textarea id="bean_tasting_notes" name="bean_tasting_notes" rows="3" maxlength="4000">{h(values.get('bean_tasting_notes', ''))}</textarea>
        </label>
    </div>"""


def method_field(values):
    return f"""<label for="method">Method
        <select id="method" name="method" required>{method_options(values.get('method', ''), 'Choose a method')}</select>
    </label>"""


def inline_bean_fields(values, *, expanded):
    return f"""<details class="inline-bean"{' open' if expanded else ''}>
        <summary>Add a bean</summary>
        {bean_fields(values)}
        <button class="button secondary" name="action" value="add-bean" formnovalidate>Add and select bean</button>
    </details>"""


def beans_page(beans):
    rows = []
    for bean in beans:
        description = " · ".join(part for part in (bean["roaster"], bean["origin"], bean["roast_level"]) if part)
        subtitle = f'<span class="support">{h(description)}</span>' if description else ""
        rows.append(f"""<li><a class="bean-row" href="/beans/{bean['id']}">
            <span class="row-name"><strong>{h(bean['name'])}</strong>{subtitle}</span>
            <span class="chevron" aria-hidden="true">›</span>
        </a></li>""")
    entries = f'<ul class="rows" role="list">{"".join(rows)}</ul>' if rows else empty("No saved beans.")
    return layout("Beans", "Beans", header("Beans", action=link("+ Add bean", "/beans/new")) + entries)


def bean_form(values, token, error="", *, bean_id=None):
    title = "Add bean" if bean_id is None else "Edit bean"
    url = "/beans/new" if bean_id is None else f"/beans/{bean_id}/edit"
    back = back_link("Beans", "/beans") if bean_id is None else back_link("Bean", f"/beans/{bean_id}")
    content = header(title, back=back)
    content += f"""<form class="panel" method="post" action="{url}">
        <input type="hidden" name="token" value="{h(token)}">
        {message(error)}{bean_fields(values)}
        <div class="form-actions"><button class="button primary">Save bean</button></div>
    </form>"""
    return layout(title, "Beans", content)


def bean_detail(bean, groups, token, error=""):
    subtitle = [part for part in (bean["roaster"], bean["origin"], bean["roast_level"]) if part]
    if bean["roast_date"]:
        subtitle.append(f'Roasted {date_label(date.fromisoformat(bean["roast_date"]))}')
    bean_url = f"/beans/{bean['id']}"
    restore = ""
    if bean["archived"]:
        restore = f"""<form method="post" action="{bean_url}/restore">
            <input type="hidden" name="token" value="{h(token)}">
            <button class="button secondary" type="submit">Restore bean</button>
        </form>"""
    actions = f'<div class="actions">{link("Edit bean", f"{bean_url}/edit", style="secondary")}{restore}</div>'
    content = header(bean["name"], " · ".join(subtitle), actions, back_link("Beans", "/beans"))
    content += message(error)
    if bean["archived"]:
        content += '<p class="hint" role="status">Removed from saved beans.</p>'
    if bean["tasting_notes"]:
        content += f'<section class="panel"><h2>Tasting notes</h2><p class="notes">{h(bean["tasting_notes"])}</p></section>'
    content += '<h2>Brews</h2>' + (day_sections(groups) if groups else empty("No brews logged for this bean."))
    if not bean["archived"]:
        content += f"""<details class="delete">
            <summary>Remove bean</summary>
            <p>Remove this bean from your saved beans? Past brews will stay in your journal.</p>
            <form method="post" action="{bean_url}/remove">
                <input type="hidden" name="token" value="{h(token)}">
                <button class="button danger" type="submit">Confirm removal</button>
            </form>
        </details>"""
    return layout(bean["name"], "Beans", content)


def flavor_chart(values, *, live=False):
    ratings = [str(values.get(key) or "") for key in ATTRIBUTES]
    ratings = [rating if rating in ("1", "2", "3", "4", "5") else "" for rating in ratings]
    if not live and not any(ratings):
        return ""
    summary = ", ".join(
        f"{key.title()} {rating + ' out of 5' if rating else 'unrated'}"
        for key, rating in zip(ATTRIBUTES, ratings)
    )
    data = ",".join(ratings)
    labels = "".join(f'<span class="axis axis-{key}">{key.title()}</span>' for key in ATTRIBUTES)
    visibility = " hidden" if not any(ratings) else ""
    return f"""<figure class="flavor-chart" data-ratings="{h(data)}"{visibility}>
        <div class="chart-plot" aria-hidden="true">
            <canvas width="640" height="480"></canvas>{labels}
        </div>
        <figcaption class="chart-values">{h(summary)}</figcaption>
    </figure>"""


def flavor_controls(values):
    choices = (("", "Unrated"), ("1", "1"), ("2", "2"), ("3", "3"), ("4", "4"), ("5", "5"))
    return "".join(
        f"""<div>
            <label for="{key}">{key.title()}
                <select id="{key}" name="{key}" data-flavor aria-describedby="{key}-description">
                    {''.join(option(value, label, values.get(key, '')) for value, label in choices)}
                </select>
            </label>
            <p class="rating-description" id="{key}-description">{h(FLAVOR_DESCRIPTIONS[key])}</p>
        </div>"""
        for key in ATTRIBUTES
    )


def recipe_settings(values, *, saved_recipe=False):
    numeric = 'inputmode="decimal" maxlength="40"'
    grinder_used = "" if saved_recipe else input_field(
        "Grinder used", "grinder_used", values, attrs=f'maxlength="{GRINDER_NAME_LIMIT}"',
    )
    pour_over_fields = ""
    if saved_recipe:
        grind_options = option("", "Choose a grind size", values.get("grind_size", "")) + "".join(
            option(size, size, values.get("grind_size", "")) for size in GRIND_SIZES
        )
        pour_over_fields = f"""<div class="method-fields" data-method="pour-over">
            {input_field('Coffee-to-water ratio', 'water_ratio', values, attrs='placeholder="1:15" maxlength="40"')}
            <label for="grind_size">Grind size
                <select id="grind_size" name="grind_size">{grind_options}</select>
            </label>
        </div>"""
    return f"""<section class="panel">
        <h2>Recipe settings <span class="optional">Optional</span></h2>
        <div class="field-grid">
            {pour_over_fields}
            {input_field('Coffee dose (g)', 'dose', values, attrs=numeric)}
            {grinder_used}
            {input_field('Grinder setting', 'grinder', values, attrs='maxlength="120"')}
            {input_field('Brew duration (s)', 'duration', values, attrs=numeric)}
            {input_field('Water temperature (°C)', 'temperature', values, attrs=numeric)}
            <div class="method-fields" data-method="espresso">
                {input_field('Beverage yield (g)', 'yield_grams', values, attrs=numeric)}
            </div>
            <div class="method-fields" data-method="pour-over">
                {input_field('Water poured (g)', 'water_grams', values, attrs=numeric)}
                {input_field('Dripper', 'dripper', values, attrs='maxlength="120"')}
            </div>
        </div>
        <p class="ratio-preview" hidden>Ratio <output id="ratio-value" for="dose yield_grams water_grams"></output></p>
    </section>"""


def brew_form(values, beans, token, *, brew_id=None, recipe_id=None, recipe_query="", error="", adding=False):
    editing = brew_id is not None
    title = "Edit brew" if editing else "Log brew"
    if editing:
        section, url, back = "Journal", f"/brews/{brew_id}/edit", back_link("Brew", f"/brews/{brew_id}")
    elif recipe_id is not None:
        section, url, back = "Recipes", f"/recipes/{recipe_id}/brew", back_link("Recipe", f"/recipes/{recipe_id}{recipe_query}")
    else:
        section, url, back = "Today", "/brews/new", back_link("Today", "/")
    current_bean_id = values.get("bean_id", "")
    available_beans = bean_options(beans, current_bean_id, "Choose a bean")
    removed_bean = next((bean for bean in beans if bean["archived"]), None) if editing else None
    bean_hint = ""
    if removed_bean is not None:
        keep_current = "keep" if str(current_bean_id) == str(removed_bean["id"]) else current_bean_id
        available_beans += option("keep", "Keep current bean", keep_current)
        bean_hint = f'<p class="hint">This brew used {h(removed_bean["name"])}, which was removed from saved beans.</p>'
    content = header(title, back=back)
    content += f"""<form class="brew-form" action="{url}" method="post" data-recipe-settings>
        <input type="hidden" name="token" value="{h(token)}">
        <button type="submit" name="action" value="save-brew" hidden aria-hidden="true" tabindex="-1"></button>
        {message(error)}
        <section class="panel">
            <h2>Brew details</h2>
            {bean_hint}
            <div class="field-grid">
                <label for="bean_id">Bean
                    <select id="bean_id" name="bean_id" required>{available_beans}</select>
                </label>
                {method_field(values)}
                {input_field('Date and time', 'brewed_at', values, kind='datetime-local', attrs='required')}
            </div>
            {inline_bean_fields(values, expanded=adding or not beans)}
        </section>
        {recipe_settings(values)}
        <section class="panel">
            <h2>Tasting <span class="optional">Optional</span></h2>
            <div class="tasting-layout">
                <div>
                    <p class="hint">Intensity from 1 (subtle) to 5 (pronounced).</p>
                    <div class="ratings">{flavor_controls(values)}</div>
                    <p class="tasting-reference"><a href="https://www.coffeeionado.com/blogs/the-academy/coffee-sensory" target="_blank" rel="noopener noreferrer">Coffeeionado’s sensory guide</a></p>
                </div>
                {flavor_chart(values, live=True)}
            </div>
            <div class="tasting-notes">
                <label for="impression">Tasting impression
                    <select id="impression" name="impression">
                        {option('', 'None', values.get('impression', ''))}
                        {''.join(option(item, item, values.get('impression', '')) for item in IMPRESSIONS)}
                    </select>
                </label>
                <label for="notes">Notes
                    <textarea id="notes" name="notes" rows="4" maxlength="4000">{h(values.get('notes', ''))}</textarea>
                </label>
            </div>
        </section>
        <div class="form-actions"><button class="button primary" name="action" value="save-brew">Save brew</button></div>
    </form>"""
    return layout(title, section, content)


def recipe_entries(brew, *, saved_recipe=False, steps=()):
    entries = [
        ("Coffee dose", brew["dose"], " g"),
        ("Grinder used", None if saved_recipe else brew["grinder_used"], ""),
        ("Grinder setting", brew["grinder"], ""),
        ("Brew duration", brew["duration"], " s"),
        ("Water temperature", brew["temperature"], " °C"),
    ]
    pour_over_recipe = saved_recipe and brew["method"] == "pour-over"
    if brew["method"] == "espresso":
        entries.append(("Beverage yield", brew["yield_grams"], " g"))
    else:
        water = recipe_water_grams(brew, steps) if pour_over_recipe else brew["water_grams"]
        entries.extend([("Water poured", water, " g"), ("Dripper", brew["dripper"], "")])
    ratio = recipe_scale_ratio(brew, steps) if pour_over_recipe else brew_ratio(brew["dose"], brew_output(brew))
    if pour_over_recipe:
        if brew["grind_size"]:
            entries.insert(0, ("Grind size", brew["grind_size"], ""))
        if ratio is not None:
            entries.insert(0, ("Coffee-to-water ratio", ratio_label(ratio), ""))
    elif ratio is not None:
        label = "Coffee-to-yield ratio" if brew["method"] == "espresso" else "Coffee-to-water ratio"
        entries.append((label, ratio_label(ratio), ""))
    return "".join(
        f"<div><dt>{h(label)}</dt><dd>{h(format(value, '.12g') if isinstance(value, float) else value)}{unit}</dd></div>"
        for label, value, unit in entries if value is not None and value != ""
    )


def recipe_step_list(steps):
    if not steps:
        return ""
    rows = []
    total_water = 0
    for step in steps:
        title = f'<strong>{h(step["title"])}</strong>' if step["title"] else ""
        start = step["start_seconds"]
        water = step["water_grams"]
        details = []
        if start is not None:
            minutes, seconds = divmod(start, 60)
            details.append(f"Start at {minutes}:{seconds:02d}")
        if water is not None:
            details.append(f"{water:.12g} g water")
            total_water += water
        details.append(f"{total_water:.12g} g total water" if isfinite(total_water) else "Water total unavailable")
        summary = f'<p class="support">{h(" · ".join(details))}</p>'
        instructions = f'<p class="step-instructions">{h(step["instructions"])}</p>' if step["instructions"] else ""
        rows.append(f"<li>{title}{summary}{instructions}</li>")
    return f'<section class="panel"><h2>Brew steps</h2><ol class="recipe-steps">{"".join(rows)}</ol></section>'


def recipe_scaler(recipe, steps, scale_by, amount):
    if recipe["method"] != "pour-over":
        return ""
    if recipe_scale_ratio(recipe, steps) is None:
        return '<section class="panel"><h2>Batch size</h2><p class="support">Add a coffee-to-water ratio in Edit recipe to scale this recipe.</p></section>'
    url = f"/recipes/{recipe['id']}"
    choices = option("coffee", "Coffee", scale_by) + option("water", "Water", scale_by)
    reset = link("Reset", url, style="quiet") if amount else ""
    return f"""<section class="panel">
        <h2>Batch size</h2>
        <form class="scale-fields" action="{url}" method="get">
            <label for="scale-by">Scale by <select id="scale-by" name="scale_by">{choices}</select></label>
            {input_field('Amount (g)', 'amount', {'amount': amount}, attrs='required inputmode="decimal" maxlength="40"')}
            <button class="button secondary" type="submit">Scale recipe</button>
            {reset}
        </form>
    </section>"""


def recipe_detail(recipe, token, error="", *, steps=(), scale_by="coffee", amount="", scale_query=""):
    recipe_url = f"/recipes/{recipe['id']}"
    name = recipe["name"]
    subtitle = METHODS[recipe["method"]]
    log_label = "Log scaled brew" if scale_query else "Log brew"
    actions = f'<div class="actions">{link("Edit recipe", f"{recipe_url}/edit", style="secondary")}{link(log_label, f"{recipe_url}/brew{scale_query}")}</div>'
    content = header(name, subtitle, actions, back_link("Recipes", "/recipes"))
    content += message(error)
    content += recipe_scaler(recipe, steps, scale_by, amount)
    entries = recipe_entries(recipe, saved_recipe=True, steps=steps)
    if entries:
        content += f'<section class="panel"><h2>Recipe settings</h2><dl class="recipe">{entries}</dl></section>'
    content += recipe_step_list(steps)
    content += f"""<details class="delete">
        <summary>Delete recipe</summary>
        <p>Remove this saved recipe?</p>
        <form method="post" action="{recipe_url}/delete">
            <input type="hidden" name="token" value="{h(token)}">
            <button class="button danger" type="submit">Confirm delete</button>
        </form>
    </details>"""
    return layout(name, "Recipes", content)


def brew_detail(brew, token, error=""):
    brew_id = brew["id"]
    name = brew["bean_name"]
    day = local_datetime(brew["brewed_at"]).date()
    subtitle = f"{METHODS[brew['method']]} · {date_label(day)} · {time_label(brew)}"
    actions = f"""<div class="actions">
        {link('Edit brew', f'/brews/{brew_id}/edit', style='secondary')}
        {link('Save as recipe', f'/brews/{brew_id}/save-recipe', style='secondary')}
        {link('Brew again', f'/brews/{brew_id}/repeat')}
    </div>"""
    content = header(name, subtitle, actions, back_link("Journal", "/history"))
    content += message(error)
    recipe = recipe_entries(brew)
    if recipe:
        content += f'<section class="panel"><h2>Recipe</h2><dl class="recipe">{recipe}</dl></section>'
    chart = flavor_chart(dict(brew))
    impression = f'<p class="impression">{h(brew["impression"])}</p>' if brew["impression"] else ""
    notes = f'<p class="notes">{h(brew["notes"])}</p>' if brew["notes"] else ""
    if chart or impression or notes:
        content += f'<section class="panel"><h2>Tasting</h2>{impression}{chart}{notes}</section>'
    content += f"""<details class="delete">
        <summary>Delete brew</summary>
        <p>Delete this entry from your journal?</p>
        <form method="post" action="/brews/{brew_id}/delete">
            <input type="hidden" name="token" value="{h(token)}">
            <button class="button danger" type="submit">Confirm delete</button>
        </form>
    </details>"""
    return layout(name, "Journal", content)
