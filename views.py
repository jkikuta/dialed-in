"""Server-rendered pages for the coffee journal."""

from datetime import date
from html import escape

from journal import ATTRIBUTES, IMPRESSIONS, METHODS, brew_ratio, local_datetime


def h(value):
    return escape(str(value), quote=True)


def date_label(day, *, weekday=False):
    if weekday:
        return f"{day:%A, %B} {day.day}, {day.year}"
    return f"{day:%B} {day.day}, {day.year}"


def time_label(brew):
    return local_datetime(brew["brewed_at"]).strftime("%I:%M %p").lstrip("0")


def layout(title, section, content):
    navigation = []
    for label, url in (("Today", "/"), ("History", "/history"), ("Beans", "/beans")):
        current = ' aria-current="page"' if label == section else ""
        navigation.append(f'<a href="{url}"{current}>{label}</a>')
    return f"""<!doctype html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="theme-color" content="#f6f3ed">
    <title>{h(title)} · Dialed In</title>
    <link rel="stylesheet" href="/static/journal.css">
    <script src="/static/journal.js" defer></script>
</head>
<body>
    <a class="skip-link" href="#main">Skip to content</a>
    <header class="sidebar">
        <a class="brand" href="/"><span class="brand-mark" aria-hidden="true"></span>Dialed In</a>
        <nav aria-label="Main navigation">{''.join(navigation)}</nav>
    </header>
    <main id="main">{content}</main>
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
    return option("", prompt, current) + "".join(
        option(
            bean["id"],
            f'{bean["name"]} · {bean["roaster"]}' if bean["roaster"] else bean["name"],
            current,
        ) for bean in beans
    )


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
        f'<section class="day"><h2>{h(date_label(day, weekday=True))}</h2>{brew_list(brews)}</section>'
        for day, brews in groups
    )


def today(brews, day):
    title = header("Today", date_label(day, weekday=True), link("+ Log brew", "/brews/new"))
    entries = brew_list(brews) if brews else empty("No brews logged today.")
    return layout("Today", "Today", title + entries)


def history(groups, beans, selected_bean, method):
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
    entries = day_sections(groups) if groups else empty("No brews match these filters." if selected_bean or method else "No brews logged yet.")
    return layout("History", "History", header("History") + filters + entries)


def bean_fields(values):
    return f"""<div class="field-grid">
        {input_field('Bean name', 'bean_name', values, attrs='maxlength="120"')}
        {input_field('Roaster', 'bean_roaster', values, attrs='maxlength="120"')}
        {input_field('Roast date', 'bean_roast_date', values, kind='date')}
    </div>"""


def beans_page(beans):
    rows = []
    for bean in beans:
        roaster = f'<span class="support">{h(bean["roaster"])}</span>' if bean["roaster"] else ""
        rows.append(f"""<li><a class="bean-row" href="/beans/{bean['id']}">
            <span class="row-name"><strong>{h(bean['name'])}</strong>{roaster}</span>
            <span class="chevron" aria-hidden="true">›</span>
        </a></li>""")
    entries = f'<ul class="rows" role="list">{"".join(rows)}</ul>' if rows else empty("No beans added yet.")
    return layout("Beans", "Beans", header("Beans", action=link("+ Add bean", "/beans/new")) + entries)


def bean_form(values, token, error=""):
    content = header("Add bean", back=back_link("Beans", "/beans"))
    content += f"""<form class="panel" method="post" action="/beans/new">
        <input type="hidden" name="token" value="{h(token)}">
        {message(error)}{bean_fields(values)}
        <div class="form-actions"><button class="button primary">Save bean</button></div>
    </form>"""
    return layout("Add bean", "Beans", content)


def bean_detail(bean, groups):
    subtitle = [bean["roaster"]] if bean["roaster"] else []
    if bean["roast_date"]:
        subtitle.append(f'Roasted {date_label(date.fromisoformat(bean["roast_date"]))}')
    content = header(bean["name"], " · ".join(subtitle), back=back_link("Beans", "/beans"))
    content += '<h2>Brews</h2>' + (day_sections(groups) if groups else empty("No brews logged for this bean."))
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
        f'<label for="{key}">{key.title()}<select id="{key}" name="{key}" data-flavor>'
        + "".join(option(value, label, values.get(key, "")) for value, label in choices)
        + "</select></label>"
        for key in ATTRIBUTES
    )


def brew_form(values, beans, token, *, brew_id=None, error="", adding=False):
    editing = brew_id is not None
    title = "Edit brew" if editing else "Log brew"
    url = f"/brews/{brew_id}/edit" if editing else "/brews/new"
    back = back_link("Brew", f"/brews/{brew_id}") if editing else back_link("Today", "/")
    bean_panel = f"""<details class="inline-bean"{' open' if adding or not beans else ''}>
        <summary>Add a bean</summary>
        {bean_fields(values)}
        <button class="button secondary" name="action" value="add-bean" formnovalidate>Add and select bean</button>
    </details>"""
    numeric = 'inputmode="decimal" maxlength="40"'
    content = header(title, back=back)
    content += f"""<form class="brew-form" action="{url}" method="post">
        <input type="hidden" name="token" value="{h(token)}">
        <button type="submit" name="action" value="save-brew" hidden aria-hidden="true" tabindex="-1"></button>
        {message(error)}
        <section class="panel">
            <h2>Brew details</h2>
            <div class="field-grid">
                <label for="bean_id">Bean
                    <select id="bean_id" name="bean_id" required>{bean_options(beans, values.get('bean_id', ''), 'Choose a bean')}</select>
                </label>
                <label for="method">Method
                    <select id="method" name="method" required>{method_options(values.get('method', ''), 'Choose a method')}</select>
                </label>
                {input_field('Date and time', 'brewed_at', values, kind='datetime-local', attrs='required')}
            </div>
            {bean_panel}
        </section>
        <section class="panel">
            <h2>Recipe <span class="optional">Optional</span></h2>
            <div class="field-grid">
                {input_field('Coffee dose (g)', 'dose', values, attrs=numeric)}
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
        </section>
        <section class="panel">
            <h2>Tasting <span class="optional">Optional</span></h2>
            <div class="tasting-layout">
                <div>
                    <p class="hint">Intensity from 1 (subtle) to 5 (pronounced).</p>
                    <div class="ratings">{flavor_controls(values)}</div>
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
    return layout(title, "History" if editing else "Today", content)


def recipe_entries(brew):
    entries = [
        ("Coffee dose", brew["dose"], " g"),
        ("Grinder setting", brew["grinder"], ""),
        ("Brew duration", brew["duration"], " s"),
        ("Water temperature", brew["temperature"], " °C"),
    ]
    if brew["method"] == "espresso":
        entries.append(("Beverage yield", brew["yield_grams"], " g"))
    else:
        entries.extend([("Water poured", brew["water_grams"], " g"), ("Dripper", brew["dripper"], "")])
    ratio = ratio_label(brew_ratio(brew["dose"], brew_output(brew)))
    if ratio:
        label = "Coffee-to-yield ratio" if brew["method"] == "espresso" else "Coffee-to-water ratio"
        entries.append((label, ratio, ""))
    return "".join(
        f"<div><dt>{h(label)}</dt><dd>{h(format(value, '.12g') if isinstance(value, float) else value)}{unit}</dd></div>"
        for label, value, unit in entries if value is not None and value != ""
    )


def brew_detail(brew, token, error=""):
    brew_id = brew["id"]
    name = brew["bean_name"]
    day = local_datetime(brew["brewed_at"]).date()
    subtitle = f"{METHODS[brew['method']]} · {date_label(day)} · {time_label(brew)}"
    actions = f"""<div class="actions">
        {link('Edit brew', f'/brews/{brew_id}/edit', style='secondary')}
        {link('Brew again', f'/brews/{brew_id}/repeat')}
    </div>"""
    content = header(name, subtitle, actions, back_link("History", "/history"))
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
    return layout(name, "History", content)
