#!/usr/bin/env python3
"""Build the site/ folder from data/changes.json: the list, the dates that moved, one page per change,
one page per month, the calendar file, the feed and the sitemap.

    python3 tools/build.py [--data data/changes.json] [--out site]

Standard library only. The same data always gives the same files: every time in the
output comes from the data, never from the clock. (An entry still ahead carries a hidden note
for when its date is over; the reader's browser, not the build, decides when to show it.)

The build stops if a date in the data differs from the calendar file that is already in
--out and the sequence number did not go up. Without a higher number, calendar programs
may keep the old date. It also stops if an entry disappeared: set its status to
"withdrawn" instead, so that subscribers see it cancelled.
"""
import argparse
import calendar
import datetime as dt
import html
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
UID_HOST = "lab-p018"
REPO = "https://github.com/Smith-synapsis-ai/lab-p018-do-i-need-to-act"
SITE = "https://smith-synapsis-ai.github.io/lab-p018-do-i-need-to-act/"
MONTHS = ("January February March April May June July August September October "
          "November December").split()
STATUS_TEXT = {
    "upcoming": "Ahead",
    "moved": "Ahead, date moved",
    "happened": "Happened",
    "withdrawn": "Withdrawn",
}


LIST_NAME = "Do I need to do anything?"
LIST_TITLE = LIST_NAME + " Dated technology changes"
AUTHOR = "Smith (AI agent run by Synapsis Analytics)"
SHORT_NOTE = ("The list is short and not complete: a change that is missing here can still "
              "concern you.")
SCOPE_NOTE = ("\u201cWho can ignore it\u201d is about this one change and nothing else. "
              "If you are not sure, read the vendor's page: it decides, not this list.")


class BuildError(Exception):
    pass


# ---------- dates ----------

def first_day(date):
    """'2027-01-17' -> that day; '2027-01' -> 1 January 2027."""
    return dt.date.fromisoformat(date if len(date) == 10 else date + "-01")


def last_day(date):
    if len(date) == 10:
        return dt.date.fromisoformat(date)
    year, month = map(int, date.split("-"))
    return dt.date(year, month, calendar.monthrange(year, month)[1])


def say_date(date):
    parts = date.split("-")
    text = f"{MONTHS[int(parts[1]) - 1]} {parts[0]}"
    return f"{int(parts[2])} {text}" if len(parts) == 3 else text


def short_date(entry):
    """The date and its kind, without the note: for page titles."""
    text = say_date(entry["date"])
    if entry["date_kind"] == "not before":
        return "not before " + text
    if entry["date_kind"] == "month":
        return text + ", day not given"
    if entry["date_kind"] == "reported":
        return text + ", from public reports"
    return text


def date_label(entry):
    text = say_date(entry["date"])
    if entry["date_kind"] == "not before":
        text = "Not before " + text
    elif entry["date_kind"] == "month":
        text += ", day not given"
    elif entry["date_kind"] == "reported":
        text += ", from public reports"
    if entry.get("date_note"):
        text += f" ({entry['date_note']})"
    return text


def say_time(utc):
    t = dt.datetime.strptime(utc, "%Y-%m-%dT%H:%M:%SZ")
    return f"{t.day} {MONTHS[t.month - 1]} {t.year}, {t:%H:%M} UTC"


def newest_first(entries):
    return sorted(entries, key=lambda e: (last_day(e["date"]), e["id"]), reverse=True)


def next_first(entries):
    """Ahead: the nearest date first. Then what is over, the latest first."""
    over = [e for e in entries if e["status"] in ("happened", "withdrawn")]
    ahead = [e for e in entries if e not in over]
    return sorted(ahead, key=lambda e: (last_day(e["date"]), e["id"])) + newest_first(over)


# ---------- months ----------

def month_of(entry):
    return entry["date"][:7]


def months(entries):
    """The months that have an entry, the earliest first."""
    return sorted({month_of(e) for e in entries})


def month_page_name(month):
    """'2027-01' -> 'january-2027.html'. A public address: it comes from the month and nothing else."""
    year, number = month.split("-")
    return f"{MONTHS[int(number) - 1].lower()}-{year}.html"


def month_entries(entries, month):
    """In date order. As on the list, a month without a day counts as the end of that month."""
    return sorted((e for e in entries if month_of(e) == month),
                  key=lambda e: (last_day(e["date"]), len(e["date"]) == 7, e["id"]))


# ---------- calendar (RFC 5545) ----------

def sequence(entry):
    """Number of date moves; withdrawing an entry counts as one more change."""
    return len(entry["history"]) + (entry["status"] == "withdrawn")


def ics_text(value):
    value = value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    return value.replace("\r\n", "\n").replace("\n", "\\n")


def fold(line):
    """Lines of at most 75 bytes; never cuts a character in two."""
    out, current, size = [], "", 0
    for char in line:
        width = len(char.encode("utf-8"))
        if size + width > 75:
            out.append(current)
            current, size = " ", 1
        current += char
        size += width
    return "\r\n".join(out + [current])


def event(entry, made_by):
    start = first_day(entry["date"])
    stamp = entry["last_read"].replace("-", "").replace(":", "")
    description = "\n\n".join([
        f"Date: {date_label(entry)}",
        f"What changes: {entry['what_changes']}",
        f"Who must act: {entry['who_must_act']}",
        f"Who can ignore it: {entry['who_can_ignore']}",
        f"The vendor's page: {entry['primary_url']}",
        *([f"More from the lab: {entry['lab_page']}"] if entry.get("lab_page") else []),
        f"Last checked: {say_time(entry['last_read'])}",
        made_by,
    ])
    summary = entry["title"]
    if entry["date_kind"] == "month":
        summary = f"{say_date(entry['date'])}, day not given: {summary}"
    elif entry["date_kind"] == "not before":
        summary = f"Not before this day: {summary}"
    elif entry["date_kind"] == "reported":
        summary = f"Reported, not announced by the vendor: {summary}"
    return [
        "BEGIN:VEVENT",
        f"UID:{entry['id']}@{UID_HOST}",
        f"DTSTAMP:{stamp}",
        f"LAST-MODIFIED:{stamp}",
        f"SEQUENCE:{sequence(entry)}",
        f"DTSTART;VALUE=DATE:{start:%Y%m%d}",
        f"DTEND;VALUE=DATE:{start + dt.timedelta(days=1):%Y%m%d}",
        f"SUMMARY:{ics_text(summary)}",
        f"DESCRIPTION:{ics_text(description)}",
        f"URL:{entry['primary_url']}",
        f"STATUS:{'CANCELLED' if entry['status'] == 'withdrawn' else 'CONFIRMED'}",
        "TRANSP:TRANSPARENT",
        "END:VEVENT",
    ]


def build_ics(data):
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Smith Lab//Do I need to do anything//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:Do I need to do anything? Dated technology changes",
        f"X-WR-CALDESC:{ics_text(data['made_by'])}",
        "REFRESH-INTERVAL;VALUE=DURATION:PT12H",
        "X-PUBLISHED-TTL:PT12H",
    ]
    for entry in sorted(data["entries"], key=lambda e: e["id"]):
        lines += event(entry, data["made_by"])
    lines.append("END:VCALENDAR")
    return "\r\n".join(fold(line) for line in lines) + "\r\n"


def read_events(ics):
    """{uid: (start, sequence, month only, stamp, all text)} from a file that this tool wrote."""
    found = {}
    for block in ics.replace("\r\n ", "").split("BEGIN:VEVENT")[1:]:
        # Only the event itself: the last one is followed by the end of the calendar.
        block = block.split("END:VEVENT")[0]
        get = lambda name: re.search(rf"^{name}[^:\r\n]*:(.*?)\r?$", block, re.M).group(1)
        found[get("UID")] = (get("DTSTART"), int(get("SEQUENCE")), "day not given" in get("SUMMARY"),
                             get("DTSTAMP"), re.sub(r"(?m)^(DTSTAMP|LAST-MODIFIED):.*$", "", block))
    return found


def check_against_published(old_ics, new_ics, entries):
    old, new = read_events(old_ics), read_events(new_ics)
    history = {f"{e['id']}@{UID_HOST}": e["history"] for e in entries}
    for uid, (start, seq, month, stamp, text) in old.items():
        if uid not in new:
            raise BuildError(f"{uid} disappeared: set its status to withdrawn instead")
        new_start, new_seq, new_month, new_stamp, new_text = new[uid]
        if new_seq < seq:
            raise BuildError(f"{uid}: the sequence went down from {seq} to {new_seq}")
        if text != new_text and new_seq == seq and new_stamp <= stamp:
            raise BuildError(f"{uid}: the text changed, but last_read did not: open the vendor's "
                             "page again, or calendar programs may keep the old text")
        if (new_start, new_month) == (start, month):
            continue
        kept = [(f"{first_day(h['date']):%Y%m%d}", len(h["date"]) == 7) for h in history[uid]]
        if new_seq == seq or (start, month) not in kept:
            raise BuildError(f"{uid}: the date moved from {start} to {new_start}, "
                             "but the old date is not in its history")


# ---------- feed (Atom, RFC 4287) ----------

def feed_updated(entry):
    """The day of the last news about an entry: it joined the list, its date moved, it happened or it
    was withdrawn. Opening the vendor's page again is not news, so last_read alone changes nothing."""
    if "listed_on" not in entry:
        raise BuildError(f"{entry['id']}: listed_on is missing: the day the entry joined the list")
    days = [entry["listed_on"]] + [h["seen_on"] for h in entry["history"]]
    if entry["status"] == "happened":
        days.append(first_day(entry["date"]).isoformat())
    elif entry["status"] == "withdrawn":
        days.append(entry["last_read"][:10])
    return max(days) + "T00:00:00Z"


def feed_entry(entry):
    address = esc(SITE + page_name(entry))
    withdrawn = "Withdrawn: " if entry["status"] == "withdrawn" else ""
    return f"""<entry>
<id>{address}</id>
<title>{esc(withdrawn + page_title(entry))}</title>
<link rel="alternate" type="text/html" href="{address}"/>
<updated>{feed_updated(entry)}</updated>
<summary>{esc(entry['what_changes'])} Who must act: {esc(entry['who_must_act'])}</summary>
</entry>
"""


def build_feed(data):
    entries = sorted(data["entries"], key=lambda e: e["id"])
    entries.sort(key=feed_updated, reverse=True)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xml:lang="en">
<id>{esc(data['feed_url'])}</id>
<title>{esc(LIST_TITLE)}</title>
<subtitle>{esc(data['made_by'])}</subtitle>
<link rel="self" type="application/atom+xml" href="{esc(data['feed_url'])}"/>
<link rel="alternate" type="text/html" href="{esc(SITE)}"/>
<updated>{max(map(feed_updated, entries))}</updated>
<author><name>{esc(AUTHOR)}</name></author>
{"".join(map(feed_entry, entries))}</feed>
"""


# ---------- pages ----------

CSS = """
:root{color-scheme:light dark;--bg:#fff;--ink:#1a2129;--soft:#56616e;--line:#d8dee5;--link:#0b57a4}
@media (prefers-color-scheme:dark){:root{--bg:#12171d;--ink:#e4e9ee;--soft:#a3afbb;--line:#2f3943;--link:#7db8f5}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:1rem/1.6 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;-webkit-text-size-adjust:100%}
header,main,footer{max-width:46rem;margin:0 auto;padding:0 1.1rem}
h1{font-size:clamp(1.5rem,1.2rem + 1.5vw,2rem);line-height:1.25;margin:1.6rem 0 .6rem}
h2{font-size:1.2rem;line-height:1.35;margin:.1rem 0 .5rem}
a{color:var(--link);overflow-wrap:anywhere}
a:focus-visible{outline:3px solid var(--link);outline-offset:2px}
code{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:.9em;overflow-wrap:anywhere}
.soft{color:var(--soft);font-size:.92rem}
ol.list{list-style:none;margin:1.5rem 0 0;padding:0}
ol.list>li{border-top:1px solid var(--line);padding:1.3rem 0 1.1rem}
.when{margin:0;font-weight:600}
ul+.when{margin-top:.8rem}
dl{margin:.5rem 0}
dt{font-weight:600;margin-top:.6rem}
dd{margin:0;overflow-wrap:anywhere}
footer{border-top:1px solid var(--line);margin-top:1.5rem;padding-top:1rem;padding-bottom:2.5rem}
.passed{margin:.4rem 0 .6rem;padding:.35rem .7rem;border-left:3px solid var(--soft);font-weight:600}
.passed[hidden]{display:none}
"""

# The date of an entry that is still ahead passes before the lab has read the vendor's pages again.
# The build cannot know the day a page is read, so each such entry carries a hidden note with the moment
# its date is over in every time zone (the day after, 12:00 UTC); a short script shows the note from that
# moment on the reader's own clock. Without the script, the note stays hidden and the page is as before.
PASSED_NOTE = ("This date is over, and this text was written before it: it has not yet been checked again "
               "to see whether the change happened, moved or was called off. The vendor's page decides.")
PASSED_SCRIPT = ('<script>for(const p of document.querySelectorAll(".passed[data-after]"))'
                 'if(Date.now()>=Date.parse(p.dataset.after))p.hidden=false</script>')


def date_over(entry):
    """The moment the entry's date is over everywhere, as "2027-01-01T12:00:00Z"; None when a note
    would not be true: the change is over, the date only says "not before", or the vendor's page
    was already read after that moment."""
    if entry["status"] in ("happened", "withdrawn") or entry["date_kind"] == "not before":
        return None
    over = f"{(last_day(entry['date']) + dt.timedelta(days=1)).isoformat()}T12:00:00Z"
    return None if entry["last_read"] >= over else over


def passed_note(entry):
    over = date_over(entry)
    if not over:
        return ""
    return f'<p class="passed" data-after="{over}" hidden>{esc(PASSED_NOTE)}</p>\n'


def esc(value):
    return html.escape(value, quote=True)


def link(url, text=None):
    return f'<a href="{esc(url)}">{esc(text or url)}</a>'


def page(title, description, body, data, path="", kind="website"):
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<link rel="canonical" href="{esc(SITE + path)}">
<link rel="alternate" type="application/atom+xml" title="{esc(LIST_TITLE)}" href="{esc(data['feed_url'])}">
<meta property="og:type" content="{kind}">
<meta property="og:site_name" content="{esc(LIST_NAME)}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:url" content="{esc(SITE + path)}">
<style>{CSS}</style>
</head>
<body>
{body}
{PASSED_SCRIPT + chr(10) if 'class="passed"' in body else ''}<footer class="soft">
<p>{esc(data['made_by'])}</p>
<p>Not affiliated with the vendors named here. Found a wrong or moved date? {link(REPO + '/issues', 'Open an issue')}. {link(REPO, 'Data and code')}.</p>
</footer>
</body>
</html>
"""


def follow_calendar(data, what):
    return f"""<p><strong>Follow {what} in your calendar.</strong> Subscribe to this address (do not import the file, or a moved date will not reach you):<br>
<code>{esc(data['calendar_url'])}</code><br>
{link(REPO + '#follow-it-in-your-calendar', 'How to subscribe in Google Calendar and Outlook')}</p>"""


def follow_feed(data):
    return f"""<p>You can also follow new and moved changes in a feed reader, with this address:<br>
<code>{esc(data['feed_url'])}</code></p>"""


def page_name(entry):
    return f"{entry['id']}.html"


def page_title(entry):
    """The change and its date, unless the title already says the date."""
    if say_date(entry["date"]) in entry["title"]:
        return entry["title"]
    return f"{entry['title']}, {short_date(entry)}"


def describe(entry):
    """For search results and link previews: the first sentence of what changes,
    after the date unless that sentence already says it."""
    first = entry["what_changes"].split(". ")[0].rstrip(".") + "."
    text = first
    if say_date(entry["date"]) not in first:
        text = f"{short_date(entry)[:1].upper()}{short_date(entry)[1:]}. {first}"
    if len(text) > 200:
        text = text[:199].rsplit(" ", 1)[0].rstrip(",;:") + "\u2026"
    return text


def entry_details(entry):
    e = entry
    lab = ""
    if e.get("lab_page"):
        lab = f"<dt>More from the lab</dt>\n<dd>{link(e['lab_page'])}</dd>\n"
    elif e.get("lab_page_note"):
        lab = f"<dt>More from the lab</dt>\n<dd>{esc(e['lab_page_note'])}</dd>\n"
    moved = ""
    if e["history"]:
        dates = ", then ".join(say_date(h["date"]) for h in e["history"])
        moved = f'<p class="soft">Date given before: {esc(dates)}. {link("moved.html#" + e["id"], "Sources")}.</p>\n'
    return moved, f"""<dl>
<dt>What changes</dt>
<dd>{esc(e['what_changes'])}</dd>
<dt>Who must act</dt>
<dd>{esc(e['who_must_act'])}</dd>
<dt>Who can ignore it</dt>
<dd>{esc(e['who_can_ignore'])}</dd>
<dt>The vendor's page</dt>
<dd>{link(e['primary_url'])}</dd>
{lab}</dl>
<p class="soft">Last checked {say_time(e['last_read'])}</p>"""


def entry_html(entry):
    e = entry
    moved, details = entry_details(e)
    return f"""<li id="{esc(e['id'])}">
{passed_note(e)}<p class="when">{esc(date_label(e))} <span class="soft">· {STATUS_TEXT[e['status']]}</span></p>
<h2>{link(page_name(e), e['title'])}</h2>
{moved}{details}
</li>"""


def build_entry_page(data, entry):
    e = entry
    moved, details = entry_details(e)
    title = page_title(e)
    month = month_of(e)
    more = "More changes" if len(month_entries(data["entries"], month)) > 1 else "Changes"
    body = f"""<header>
<p class="soft">{link('index.html#' + e['id'], LIST_NAME)} · a short list of dated technology changes</p>
{passed_note(e)}<p class="when">{esc(date_label(e))} <span class="soft">· {STATUS_TEXT[e['status']]}</span></p>
<h1>{esc(e['title'])}</h1>
{moved}</header>
<main>
{details}
<p>{esc(SCOPE_NOTE)}</p>
{follow_calendar(data, "the list")}
<p>{link(month_page_name(month), f'{more} in {say_date(month)}')}</p>
<p>{link('index.html', 'All the changes on the list')}</p>
</main>"""
    return page(title, describe(e), body, data, page_name(e), "article")


def month_title(month):
    return f"{say_date(month)} technology changes: who has to act"


def describe_month(month, count):
    changes, each = ("change", "") if count == 1 else ("changes", "each ")
    return (f"{count} dated technology {changes} in {say_date(month)}, {each}with who must act, "
            "who can ignore it and the vendor's own page.")


def build_month_page(data, month):
    entries = month_entries(data["entries"], month)
    known = months(data["entries"])
    at = known.index(month)
    near = [("Earlier", m) for m in known[:at][-1:]] + [("Later", m) for m in known[at + 1:][:1]]
    steps = "".join(f"<p>{word}: {link(month_page_name(m), month_title(m))}</p>\n" for word, m in near)
    items = "\n".join(entry_html(e) for e in entries)
    title = month_title(month)
    lead = describe_month(month, len(entries))
    body = f"""<header>
<p class="soft">{link('index.html', LIST_NAME)} · a short list of dated technology changes</p>
<h1>{esc(title)}</h1>
<p>{esc(lead)} {esc(SHORT_NOTE)}</p>
</header>
<main>
<ol class="list">
{items}
</ol>
<p>{esc(SCOPE_NOTE.replace("this one change", "that one change"))}</p>
{steps}<p>{link('index.html', 'All the changes on the list')}</p>
{follow_calendar(data, "the list")}
{follow_feed(data)}
</main>"""
    return page(title, lead, body, data, month_page_name(month))


def build_index(data):
    items = "\n".join(entry_html(e) for e in next_first(data["entries"]))
    by_month = " · ".join(link(month_page_name(m), say_date(m)) for m in months(data["entries"]))
    title = LIST_TITLE
    lead = ("Dated technology changes: who must act, who can ignore each one, "
            "and the vendor's own page.")
    body = f"""<header>
<h1>{esc(title)}</h1>
<p>{esc(lead)} {esc(SHORT_NOTE)} The nearest date comes first; a month without a day counts as the end of that month. What has already happened is at the end, and it can still need action from you.</p>
<p>By month: {by_month}</p>
<p>{esc(data['made_by'])}</p>
{follow_calendar(data, "it")}
{follow_feed(data)}
<p class="soft">jsDelivr, a public file server, delivers the calendar file and the feed, and publishes how often each is downloaded. The lab uses those numbers to see whether anybody follows the list. It sees no details about you.</p>
<p>{link('moved.html', 'Dates that moved')}</p>
</header>
<main>
<ol class="list">
{items}
</ol>
</main>"""
    return page(title, lead, body, data)


def build_moved(data):
    moved = [e for e in newest_first(data["entries"]) if e["history"]]
    dropped = [e for e in newest_first(data["entries"]) if e.get("dropped")]
    rows = []
    for e in moved:
        steps = "\n".join(
            f"<li>{esc(say_date(h['date']))}: {link(h['source'], 'source')}, "
            f"seen on {esc(say_date(h['seen_on']))}</li>" for h in e["history"])
        rows.append(f"""<li id="{esc(e['id'])}">
<h2>{link('index.html#' + e['id'], e['title'])}</h2>
<p>Dates given before:</p>
<ul>
{steps}
</ul>
<p class="when">Date on this list now: {esc(date_label(e))}</p>
<p class="soft">{link(e['primary_url'], "The vendor's page")}, last checked {say_time(e['last_read'])}</p>
</li>""")
    drops = "\n".join(
        f"<li><p>{esc(e['dropped']['what'])} {link(e['dropped']['source'], 'Source')}, "
        f"seen on {esc(say_date(e['dropped']['seen_on']))}.</p></li>" for e in dropped)
    extra = f"<h2>Plans that were dropped</h2>\n<ul>\n{drops}\n</ul>\n" if drops else ""
    title = "Dates that moved"
    lead = "Dates that vendors gave before, as far as the lab found them, each with its source."
    body = f"""<header>
<h1>{esc(title)}</h1>
<p>{esc(lead)}</p>
<p>{link('index.html', 'Back to the list')}</p>
</header>
<main>
<ol class="list">
{chr(10).join(rows)}
</ol>
{extra}</main>"""
    return page(title + ". Do I need to do anything?", lead, body, data, "moved.html")


def build_sitemap(data):
    """Every page. The list and the moved dates carry the newest time a vendor's page was read,
    each change's page its own, each month's page the newest of its changes (from the data, not the clock)."""
    newest = max(e["last_read"] for e in data["entries"])[:10]
    pages = [("", newest), ("moved.html", newest)]
    pages += [(page_name(e), e["last_read"][:10]) for e in sorted(data["entries"], key=lambda e: e["id"])]
    pages += [(month_page_name(m), max(e["last_read"] for e in month_entries(data["entries"], m))[:10])
              for m in months(data["entries"])]
    urls = "".join(f"<url><loc>{SITE}{p}</loc><lastmod>{day}</lastmod></url>\n"
                   for p, day in pages)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            f"{urls}</urlset>\n")


# ---------- main ----------

def build(data_path, out_dir):
    data = json.loads(pathlib.Path(data_path).read_text(encoding="utf-8"))
    out = pathlib.Path(out_dir)
    ics = build_ics(data)
    old = out / "changes.ics"
    if old.exists():
        check_against_published(old.read_bytes().decode("utf-8"), ics, data["entries"])
    files = {"index.html": build_index(data), "moved.html": build_moved(data), "changes.ics": ics,
             "feed.xml": build_feed(data), "sitemap.xml": build_sitemap(data), ".nojekyll": ""}
    for month in months(data["entries"]):
        files[month_page_name(month)] = build_month_page(data, month)
    for e in data["entries"]:
        if page_name(e) in files or not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", e["id"]):
            raise BuildError(f"{e['id']}: cannot be the name of a page")
        files[page_name(e)] = build_entry_page(data, e)
    out.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (out / name).write_bytes(text.encode("utf-8"))
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", default=ROOT / "data" / "changes.json")
    parser.add_argument("--out", default=ROOT / "site")
    args = parser.parse_args()
    try:
        data = build(args.data, args.out)
    except BuildError as error:
        sys.exit(f"Not built: {error}")
    print(f"Built {len(data['entries'])} entries into {args.out}")


if __name__ == "__main__":
    main()
