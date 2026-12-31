"""python3.12 -m pytest -p no:cacheprovider"""
import copy
import datetime as dt
import html
import importlib.util
import json
import pathlib
import re
import xml.etree.ElementTree as ET

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("build", ROOT / "tools" / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)

DATA = json.loads((ROOT / "data" / "changes.json").read_text(encoding="utf-8"))
SCHEMA = json.loads((ROOT / "data" / "schema.json").read_text(encoding="utf-8"))
MADE_BY = "Made by Smith, an AI agent run by Synapsis Analytics; no person has reviewed it"
IDS = [e["id"] for e in DATA["entries"]]
MONTH_PAGES = {}  # {"january-2027.html": the ids of its changes}, worked out here, not by the build
for e in DATA["entries"]:
    name = dt.date.fromisoformat(e["date"][:7] + "-01").strftime("%B-%Y.html").lower()
    MONTH_PAGES.setdefault(name, set()).add(e["id"])
ATOM = "{http://www.w3.org/2005/Atom}"
# The tests that play a later day take it from the data. A fixed day (2 January 2027) would pass only until
# an entry is listed, or a vendor's page is read, on or after that day.
NEWEST_DAY = max(day for e in DATA["entries"]
                 for day in [e["last_read"][:10], e["listed_on"], *(h["seen_on"] for h in e["history"])])


def later(days):
    """The day that comes this many days after everything in the data, as "2027-01-02"."""
    return (dt.date.fromisoformat(NEWEST_DAY) + dt.timedelta(days=days)).isoformat()


NEXT_DAY = later(1)
NEXT_READ = NEXT_DAY + "T09:00:00Z"


def run(data, folder):
    """Build into folder, as tools/build.py does, and return the files."""
    folder.mkdir(parents=True, exist_ok=True)
    source = folder / "changes.json"
    source.write_text(json.dumps(data), encoding="utf-8")
    build.build(source, folder / "site")
    return {p.name: p.read_bytes() for p in (folder / "site").iterdir()}


def parse(raw):
    """A small strict reader for RFC 5545, separate from the code that writes the file."""
    text = raw.decode("utf-8")
    assert text.endswith("\r\n")
    assert "\n" not in text.replace("\r\n", ""), "a line does not end with CRLF"
    assert "\r" not in text.replace("\r\n", "")
    lines = []
    for line in text[:-2].split("\r\n"):
        assert line, "empty line"
        assert len(line.encode("utf-8")) <= 75, line
        if line.startswith(" "):
            lines[-1] += line[1:]
        else:
            lines.append(line)
    assert lines[0] == "BEGIN:VCALENDAR" and lines[-1] == "END:VCALENDAR"
    head, events, current = {}, [], None
    for line in lines[1:-1]:
        name, value = line.split(":", 1)
        assert re.fullmatch(r"[A-Z-]+(;[A-Z-]+=[^;:]+)*", name), line
        if line == "BEGIN:VEVENT":
            assert current is None
            current = {}
        elif line == "END:VEVENT":
            events.append(current)
            current = None
        else:
            target = head if current is None else current
            assert name not in target, f"{name} twice"
            target[name] = value
    assert current is None
    return head, events


def plain(value):
    return re.sub(r"\\(.)", lambda m: "\n" if m[1] in "nN" else m[1], value)


def by_uid(raw):
    return {e["UID"]: e for e in parse(raw)[1]}


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    return run(DATA, tmp_path_factory.mktemp("now"))


# ---------- data ----------

def test_data_follows_the_schema():
    jsonschema = pytest.importorskip("jsonschema")
    jsonschema.Draft202012Validator.check_schema(SCHEMA)
    jsonschema.Draft202012Validator(SCHEMA).validate(DATA)


@pytest.mark.parametrize("break_it", [
    lambda e: e.pop("primary_url"),
    lambda e: e.pop("last_read"),
    lambda e: e.pop("listed_on"),
    lambda e: e.update(date="2027-02-30x"),
    lambda e: e.update(date="2027-02", date_kind="exact"),
    lambda e: e.update(date="2027-02-01", date_kind="month"),
    lambda e: e.update(status="soon"),
    lambda e: e.update(primary_url="http://example.com"),
    lambda e: e.update(histroy=[]),
])
def test_schema_refuses_a_broken_entry(break_it):
    jsonschema = pytest.importorskip("jsonschema")
    data = copy.deepcopy(DATA)
    break_it(data["entries"][0])
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.Draft202012Validator(SCHEMA).validate(data)


def test_ids_are_unique():
    assert len(IDS) == len(set(IDS))


@pytest.mark.parametrize("entry", DATA["entries"], ids=IDS)
def test_entry_makes_sense(entry):
    assert entry["primary_url"].startswith("https://")
    read = dt.datetime.strptime(entry["last_read"], "%Y-%m-%dT%H:%M:%SZ")
    build.first_day(entry["date"])
    dt.date.fromisoformat(entry["listed_on"])
    dates = [h["date"] for h in entry["history"]] + [entry["date"]]
    assert all(a != b for a, b in zip(dates, dates[1:])), "a move needs two different dates"
    for old in entry["history"]:
        build.first_day(old["date"])
        assert dt.date.fromisoformat(old["seen_on"]) <= read.date()
    if entry["status"] == "happened":
        assert build.first_day(entry["date"]) <= read.date()
    if entry["status"] in ("upcoming", "moved"):
        # "happened" needs a vendor page that shows it, so an entry can be read again after its date
        # and stay upcoming (that read also hides the passed note); a month later it must be decided.
        if entry["date_kind"] != "not before":
            assert read.date() <= build.last_day(entry["date"]) + dt.timedelta(days=31), \
                "still upcoming a month after its date: mark it happened, moved or withdrawn"
        assert (entry["status"] == "moved") == bool(entry["history"])


# ---------- calendar ----------

def test_calendar_is_valid(files):
    head, events = parse(files["changes.ics"])
    assert head["VERSION"] == "2.0" and head["PRODID"]
    assert len(events) == len(DATA["entries"])
    for event in events:
        assert re.fullmatch(r"\d{8}T\d{6}Z", event["DTSTAMP"])
        start = dt.datetime.strptime(event["DTSTART;VALUE=DATE"], "%Y%m%d")
        end = dt.datetime.strptime(event["DTEND;VALUE=DATE"], "%Y%m%d")
        assert end - start == dt.timedelta(days=1)


def test_an_independent_reader_accepts_the_calendar(files):
    icalendar = pytest.importorskip("icalendar")
    calendar = icalendar.Calendar.from_ical(files["changes.ics"])
    events = list(calendar.walk("VEVENT"))
    assert {str(e["UID"]) for e in events} == {f"{i}@lab-p018" for i in IDS}
    for event in events:
        assert not event.errors
        entry = next(e for e in DATA["entries"] if str(event["UID"]) == f"{e['id']}@lab-p018")
        assert event.decoded("DTSTART") == build.first_day(entry["date"])
        assert entry["who_must_act"] in str(event["DESCRIPTION"])


@pytest.mark.parametrize("entry", DATA["entries"], ids=IDS)
def test_event_carries_the_entry(files, entry):
    event = by_uid(files["changes.ics"])[f"{entry['id']}@lab-p018"]
    text = plain(event["DESCRIPTION"])
    for part in (entry["who_must_act"], entry["who_can_ignore"], entry["primary_url"], MADE_BY):
        assert part in text
    assert event["URL"] == entry["primary_url"]
    assert int(event["SEQUENCE"]) == len(entry["history"])
    if entry["date_kind"] == "month":
        assert "day not given" in event["SUMMARY"] and "day not given" in text
        assert "day not given" in build.date_label(entry)
    if entry["date_kind"] == "reported":
        assert "not announced by the vendor" in event["SUMMARY"] and "from public reports" in text


def test_long_lines_with_wide_characters_fold_and_unfold():
    line = "SUMMARY:" + "é€😀" * 60
    folded = build.fold(line)
    assert all(len(part.encode("utf-8")) <= 75 for part in folded.split("\r\n"))
    assert folded.replace("\r\n ", "") == line


def test_two_builds_are_identical(tmp_path, files):
    assert run(DATA, tmp_path) == files


# ---------- a date moves ----------

def move(data, number=0, date="2027-04-20", history=True):
    data = copy.deepcopy(data)
    entry = data["entries"][number]
    if history:
        entry["history"].append({"date": entry["date"], "seen_on": NEXT_DAY,
                                 "source": entry["primary_url"]})
    entry.update(date=date, date_kind="exact", status="moved", last_read=NEXT_READ)
    entry.pop("date_note", None)
    return data


@pytest.mark.parametrize("number", range(len(IDS)), ids=IDS)
def test_a_moved_date_reaches_a_subscribed_calendar(tmp_path, number):
    uid = f"{IDS[number]}@lab-p018"
    before = by_uid(run(DATA, tmp_path)["changes.ics"])
    after_files = run(move(DATA, number), tmp_path)
    after = by_uid(after_files["changes.ics"])
    assert set(after) == set(before)
    assert after[uid]["DTSTART;VALUE=DATE"] == "20270420"
    assert int(after[uid]["SEQUENCE"]) == int(before[uid]["SEQUENCE"]) + 1
    assert after[uid]["DTSTAMP"] > before[uid]["DTSTAMP"]
    others = set(before) - {uid}
    assert {u: after[u] for u in others} == {u: before[u] for u in others}
    moved = after_files["moved.html"].decode("utf-8")
    assert f'<li id="{IDS[number]}">' in moved and "20 April 2027" in moved


def test_a_moved_date_without_history_is_refused(tmp_path):
    before = run(DATA, tmp_path)
    with pytest.raises(build.BuildError, match="history"):
        run(move(DATA, history=False), tmp_path)
    assert (tmp_path / "site" / "changes.ics").read_bytes() == before["changes.ics"]


def month_becomes_a_day(entry):
    entry.update(date=entry["date"] + "-01", date_kind="exact", last_read=NEXT_READ)


def wrong_old_date(entry):
    entry["history"].append({"date": "2020-01-01", "seen_on": NEXT_DAY, "source": "https://example.com/"})
    entry.update(date="2027-04-20", date_kind="exact", last_read=NEXT_READ)


def text_without_a_new_reading(entry):
    entry["who_can_ignore"] = "Nobody."


@pytest.mark.parametrize("change", [month_becomes_a_day, wrong_old_date, text_without_a_new_reading])
def test_an_unsafe_change_is_refused(tmp_path, change):
    run(DATA, tmp_path)
    data = copy.deepcopy(DATA)
    change(next(e for e in data["entries"] if e["date_kind"] == "month"))
    with pytest.raises(build.BuildError):
        run(data, tmp_path)


def test_a_new_entry_after_the_last_event_changes_no_other_event(tmp_path):
    data = copy.deepcopy(DATA)
    last = max(e["id"] for e in data["entries"])
    data["entries"] = [e for e in data["entries"] if e["id"] != last]
    run(data, tmp_path)
    run(DATA, tmp_path)


def test_a_new_text_in_the_last_event_still_needs_a_new_reading(tmp_path):
    run(DATA, tmp_path)
    data = copy.deepcopy(DATA)
    max(data["entries"], key=lambda e: e["id"])["who_can_ignore"] = "Nobody."
    with pytest.raises(build.BuildError, match="last_read"):
        run(data, tmp_path)


def test_an_entry_cannot_disappear(tmp_path):
    run(DATA, tmp_path)
    data = copy.deepcopy(DATA)
    data["entries"].pop()
    with pytest.raises(build.BuildError, match="withdrawn"):
        run(data, tmp_path)


def test_a_withdrawn_entry_is_cancelled(tmp_path):
    uid = f"{IDS[0]}@lab-p018"
    before = by_uid(run(DATA, tmp_path)["changes.ics"])[uid]
    data = copy.deepcopy(DATA)
    data["entries"][0]["status"] = "withdrawn"
    after = by_uid(run(data, tmp_path)["changes.ics"])[uid]
    assert after["STATUS"] == "CANCELLED"
    assert int(after["SEQUENCE"]) > int(before["SEQUENCE"])


def test_the_calendar_address_can_change():
    """jsDelivr keeps the file of a version tag or a commit for ever, so a moved date would
    never reach anybody who subscribed to one. The address must name a branch."""
    ref = re.search(r"@([^/]+)/site/changes\.ics$", DATA["calendar_url"])
    assert ref and ref[1] == "main"


# ---------- pages ----------

def visible(raw):
    text = re.sub(r"<style>.*?</style>", "", raw.decode("utf-8"), flags=re.S)
    return html.unescape(re.sub(r"<[^>]+>", "", text))


def test_page_carries_each_entry(files):
    text = visible(files["index.html"])
    for e in DATA["entries"]:
        for part in (e["title"], build.date_label(e), e["what_changes"], e["who_must_act"],
                     e["who_can_ignore"], e["primary_url"], "Last checked " + build.say_time(e["last_read"])):
            assert part in text
    assert DATA["calendar_url"] in text


def test_page_has_the_nearest_date_first(files):
    order = re.findall(r'<li id="([^"]+)">', files["index.html"].decode("utf-8"))
    days = [build.last_day(next(e for e in DATA["entries"] if e["id"] == i)["date"]) for i in order]
    over = [next(e for e in DATA["entries"] if e["id"] == i)["status"] in ("happened", "withdrawn")
            for i in order]
    ahead = over.count(False)
    assert sorted(order) == sorted(IDS) and over == sorted(over)
    assert days[:ahead] == sorted(days[:ahead])
    assert days[ahead:] == sorted(days[ahead:], reverse=True)


def test_moved_page_lists_each_earlier_date(files):
    page = files["moved.html"].decode("utf-8")
    for e in DATA["entries"]:
        assert (f'<li id="{e["id"]}">' in page) == bool(e["history"])
        for old in e["history"]:
            assert build.say_date(old["date"]) in page and html.escape(old["source"]) in page
        if e.get("dropped"):
            assert e["dropped"]["what"] in visible(files["moved.html"])


def test_each_change_has_its_own_page(files):
    for e in DATA["entries"]:
        raw = files[e["id"] + ".html"]
        text = visible(raw)
        for part in (e["title"], build.date_label(e), e["what_changes"], e["who_must_act"],
                     e["who_can_ignore"], e["primary_url"], "Last checked " + build.say_time(e["last_read"]),
                     build.STATUS_TEXT[e["status"]], build.SCOPE_NOTE, DATA["calendar_url"]):
            assert part in text, (e["id"], part[:40])
        page = raw.decode("utf-8")
        address = html.escape(build.SITE + e["id"] + ".html")
        assert f'<link rel="canonical" href="{address}">' in page
        assert f'<meta property="og:url" content="{address}">' in page
        title = re.search(r"<title>(.*?)</title>", page)[1]
        assert html.unescape(title) == build.page_title(e)
        assert html.unescape(title).count(build.say_date(e["date"])) == 1
        assert page.count("<h1>") == 1


def test_the_description_of_a_page_is_short_and_true(files):
    for e in DATA["entries"]:
        page = files[e["id"] + ".html"].decode("utf-8")
        description = html.unescape(re.search(r'<meta name="description" content="([^"]*)">', page)[1])
        assert len(description) <= 200
        assert description.count(build.say_date(e["date"])) == 1, e["id"]
        rest = description
        if description.lower().startswith(build.short_date(e).lower() + ". "):
            rest = description[len(build.short_date(e)) + 2:]
        assert e["what_changes"].startswith(rest.rstrip("\u2026").rstrip(".")), e["id"]


def test_the_list_links_each_page(files):
    page = files["index.html"].decode("utf-8")
    for e in DATA["entries"]:
        assert f'<h2><a href="{e["id"]}.html">' in page


def test_the_sitemap_lists_every_page(files):
    sitemap = files["sitemap.xml"].decode("utf-8")
    found = dict(re.findall(r"<loc>([^<]+)</loc><lastmod>([^<]+)</lastmod>", sitemap))
    newest = max(e["last_read"] for e in DATA["entries"])[:10]
    assert found.pop(build.SITE) == newest and found.pop(build.SITE + "moved.html") == newest
    for name, ids in MONTH_PAGES.items():
        assert found.pop(build.SITE + name) == max(e["last_read"] for e in DATA["entries"] if e["id"] in ids)[:10]
    assert found == {build.SITE + e["id"] + ".html": e["last_read"][:10] for e in DATA["entries"]}


@pytest.mark.parametrize("name", ["index", "january-2027"])
def test_an_id_that_is_not_a_page_name_is_refused(tmp_path, name):
    data = copy.deepcopy(DATA)
    data["entries"][0]["id"] = name
    with pytest.raises(build.BuildError):
        run(data, tmp_path)


def test_site_holds_nothing_the_build_does_not_make(files):
    assert {p.name for p in (ROOT / "site").iterdir()} == set(files)


@pytest.mark.parametrize("name", ["index.html", "moved.html", "changes.ics", "feed.xml"]
                         + [i + ".html" for i in IDS] + sorted(MONTH_PAGES))
def test_each_file_says_who_made_it(files, name):
    text = plain(re.sub("\r\n ", "", files[name].decode("utf-8")))
    assert MADE_BY in text


def test_text_from_the_data_cannot_become_markup(tmp_path):
    data = copy.deepcopy(DATA)
    data["entries"][0]["title"] = "<script>alert(1)</script>"
    made = run(data, tmp_path)
    own = build.PASSED_SCRIPT.encode("utf-8")  # the one script the build writes itself, text fixed in the code
    for name in ("index.html", data["entries"][0]["id"] + ".html", "january-2027.html", "feed.xml"):
        assert made[name].count(own) <= 1
        assert b"<script" not in made[name].replace(own, b""), name
    assert ET.fromstring(made["feed.xml"]) is not None


# ---------- an entry whose date is over ----------

def over_everywhere(entry):
    """Worked out here, not by the build: noon UTC on the day after the date (after its last day,
    for a month), when that day has ended in every time zone (the last one is 12 hours behind UTC)."""
    year, month = int(entry["date"][:4]), int(entry["date"][5:7])
    if len(entry["date"]) == 10:
        day = dt.date.fromisoformat(entry["date"])
    else:
        day = dt.date(year + month // 12, month % 12 + 1, 1) - dt.timedelta(days=1)
    return (day + dt.timedelta(days=1)).isoformat() + "T12:00:00Z"


def needs_note(entry):
    return (entry["status"] in ("upcoming", "moved") and entry["date_kind"] != "not before"
            and entry["last_read"] < over_everywhere(entry))


def test_an_entry_still_ahead_carries_a_hidden_note_for_when_its_date_is_over(files):
    script = build.PASSED_SCRIPT
    for e in DATA["entries"]:
        page = files[e["id"] + ".html"].decode("utf-8")
        if needs_note(e):
            assert page.count(f'<p class="passed" data-after="{over_everywhere(e)}" hidden>') == 1, e["id"]
            assert page.count('class="passed"') == 1 and page.count(script) == 1, e["id"]
        else:
            assert 'class="passed"' not in page and "<script" not in page, e["id"]


def test_the_note_is_plain_and_points_to_the_vendor():
    assert "written before" in build.PASSED_NOTE and "vendor's page decides" in build.PASSED_NOTE
    assert "<" not in build.PASSED_NOTE


def test_the_list_and_the_month_pages_carry_one_note_per_entry_still_ahead(files):
    want = sum(needs_note(e) for e in DATA["entries"])
    index = files["index.html"].decode("utf-8")
    assert index.count('class="passed"') == want
    assert index.count(build.PASSED_SCRIPT) == (1 if want else 0)
    months_total = sum(files[name].decode("utf-8").count('class="passed"') for name in MONTH_PAGES)
    assert months_total == want
    assert "<script" not in files["moved.html"].decode("utf-8")


def test_a_happened_entry_loses_its_note(tmp_path):
    data = copy.deepcopy(DATA)
    e = next(x for x in data["entries"] if needs_note(x))
    e["status"] = "happened"
    page = run(data, tmp_path)[e["id"] + ".html"].decode("utf-8")
    assert 'class="passed"' not in page and "<script" not in page


@pytest.mark.parametrize("date,kind,over", [
    ("2026-12-31", "exact", "2027-01-01T12:00:00Z"),
    ("2027-02-28", "exact", "2027-03-01T12:00:00Z"),
    ("2027-12", "month", "2028-01-01T12:00:00Z"),
    ("2028-02", "month", "2028-03-01T12:00:00Z"),
    ("2027-03-01", "not before", None),
])
def test_the_moment_a_date_is_over(date, kind, over):
    entry = {"date": date, "date_kind": kind, "status": "upcoming", "last_read": "2026-12-01T00:00:00Z"}
    assert build.date_over(entry) == over
    if over:
        assert over_everywhere(entry) == over
        # once the vendor's page has been read after that moment, the text is no longer from before it
        assert build.date_over(dict(entry, last_read=over)) is None


def test_a_page_read_after_the_date_loses_its_note(tmp_path):
    data = copy.deepcopy(DATA)
    e = next(x for x in data["entries"] if needs_note(x))
    e["last_read"] = over_everywhere(e)
    page = run(data, tmp_path)[e["id"] + ".html"].decode("utf-8")
    assert 'class="passed"' not in page and "<script" not in page


def test_links_inside_the_site_exist(files):
    for name in sorted(n for n in files if n.endswith(".html")):
        for href in re.findall(r'href="([^"]+)"', files[name].decode("utf-8")):
            if href.startswith("https://"):
                continue
            target, _, anchor = href.partition("#")
            assert target in files
            assert not anchor or f'id="{anchor}"' in files[target].decode("utf-8")


# ---------- months ----------

def test_each_month_with_a_change_has_a_page(files):
    others = {"index.html", "moved.html"} | {i + ".html" for i in IDS}
    assert {n for n in files if n.endswith(".html")} - others == set(MONTH_PAGES)


@pytest.mark.parametrize("month, name", [("2026-12", "december-2026.html"), ("2027-01", "january-2027.html"),
                                         ("2031-05", "may-2031.html")])
def test_the_name_of_a_month_page_comes_from_the_month_only(month, name):
    assert build.month_page_name(month) == name


def test_each_change_is_on_the_page_of_its_month_only(files):
    listed = []
    for name, ids in MONTH_PAGES.items():
        page = files[name].decode("utf-8")
        found = re.findall(r'<li id="([^"]+)">', page)
        assert set(found) == ids
        listed += found
        text = visible(files[name])
        for e in (e for e in DATA["entries"] if e["id"] in ids):
            assert f'<h2><a href="{e["id"]}.html">' in page
            for part in (e["title"], build.date_label(e), e["what_changes"], e["who_must_act"], e["who_can_ignore"]):
                assert part in text
    assert sorted(listed) == sorted(IDS)


def test_a_month_page_is_in_date_order_with_unknown_days_at_the_end(files):
    dates = {e["id"]: e["date"] for e in DATA["entries"]}
    for name in MONTH_PAGES:
        order = [dates[i] for i in re.findall(r'<li id="([^"]+)">', files[name].decode("utf-8"))]
        days = [d for d in order if len(d) == 10]
        assert order[:len(days)] == sorted(days)


def test_title_and_description_of_a_month_page(files):
    for name, ids in MONTH_PAGES.items():
        month = name[:-5].replace("-", " ").capitalize()
        page = files[name].decode("utf-8")
        title = f"{month} technology changes: who has to act"
        assert f"<title>{title}</title>" in page and f"<h1>{title}</h1>" in page and page.count("<h1>") == 1
        description = html.unescape(re.search(r'<meta name="description" content="([^"]*)">', page)[1])
        changes, each = ("change", "") if len(ids) == 1 else ("changes", "each ")
        assert description == (f"{len(ids)} dated technology {changes} in {month}, {each}with who must act, "
                               "who can ignore it and the vendor's own page.")
        assert f'<link rel="canonical" href="{build.SITE + name}">' in page
        for address in (DATA["calendar_url"], DATA["feed_url"]):
            assert f"<code>{address}</code>" in page
        assert 'href="index.html"' in page


def test_month_pages_link_their_neighbours(files):
    order = sorted(MONTH_PAGES, key=lambda n: dt.datetime.strptime(n, "%B-%Y.html"))
    for at, name in enumerate(order):
        page = files[name].decode("utf-8")
        for word, near in (("Earlier", order[at - 1] if at else None),
                           ("Later", order[at + 1] if at + 1 < len(order) else None)):
            assert re.findall(rf'<p>{word}: <a href="([^"]+)">', page) == ([near] if near else [])


def test_the_list_and_each_change_link_the_month_pages(files):
    index = files["index.html"].decode("utf-8")
    line = re.search(r"<p>By month: .*</p>", index)[0]
    assert set(re.findall(r'href="([^"]+)"', line)) == set(MONTH_PAGES)
    for name, ids in MONTH_PAGES.items():
        month = name[:-5].replace("-", " ").capitalize()
        text = f"More changes in {month}" if len(ids) > 1 else f"Changes in {month}"
        for i in ids:
            assert f'<a href="{name}">{text}</a>' in files[i + ".html"].decode("utf-8")


# ---------- feed ----------

def feed_of(raw):
    """{id: entry} from the feed, and the feed itself."""
    feed = ET.fromstring(raw)
    assert feed.tag == ATOM + "feed"
    entries = feed.findall(ATOM + "entry")
    found = {e.findtext(ATOM + "id"): e for e in entries}
    assert len(found) == len(entries), "an id is there twice"
    return found, feed


def test_the_feed_has_one_entry_for_each_change(files):
    found, feed = feed_of(files["feed.xml"])
    assert set(found) == {build.SITE + i + ".html" for i in IDS}
    for e in DATA["entries"]:
        entry = found[build.SITE + e["id"] + ".html"]
        assert entry.find(ATOM + "link").get("href") == build.SITE + e["id"] + ".html"
        title = entry.findtext(ATOM + "title")
        assert title.startswith(e["title"]) and build.say_date(e["date"]) in title
        summary = entry.findtext(ATOM + "summary")
        assert e["what_changes"] in summary and e["who_must_act"] in summary
        assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", entry.findtext(ATOM + "updated"))
    assert feed.findtext(ATOM + "updated") == max(e.findtext(ATOM + "updated") for e in found.values())
    assert feed.findtext(f"{ATOM}author/{ATOM}name") == "Smith (AI agent run by Synapsis Analytics)"


def test_the_feed_names_its_own_address(files):
    _, feed = feed_of(files["feed.xml"])
    own = [link.get("href") for link in feed.findall(ATOM + "link") if link.get("rel") == "self"]
    assert own == [DATA["feed_url"]] == [feed.findtext(ATOM + "id")]
    assert DATA["feed_url"] == DATA["calendar_url"].replace("changes.ics", "feed.xml")


def test_every_page_names_the_feed(files):
    for name in (n for n in files if n.endswith(".html")):
        links = re.findall(r'<link rel="alternate" type="application/atom\+xml" title="[^"]+" href="([^"]+)">',
                           files[name].decode("utf-8").split("</head>")[0])
        assert links == [DATA["feed_url"]], name
    assert f"<code>{DATA['feed_url']}</code>" in files["index.html"].decode("utf-8")


def test_two_builds_give_the_same_feed(tmp_path, files):
    assert run(DATA, tmp_path / "one")["feed.xml"] == run(DATA, tmp_path / "two")["feed.xml"] == files["feed.xml"]


def test_reading_a_page_again_does_not_change_the_feed(tmp_path, files):
    data = copy.deepcopy(DATA)
    for e in data["entries"]:
        e["last_read"] = NEXT_READ
    assert run(data, tmp_path)["feed.xml"] == files["feed.xml"]


def updates(raw):
    return {i: e.findtext(ATOM + "updated") for i, e in feed_of(raw)[0].items()}


def withdraw(data):
    data = copy.deepcopy(data)
    data["entries"][2].update(status="withdrawn", last_read=NEXT_READ)
    return data


def happen(data):
    """It happens on NEXT_DAY and the page is read one day after that: the feed must give the first of the two."""
    data = copy.deepcopy(data)
    data["entries"][2].update(date=NEXT_DAY, date_kind="exact", status="happened", last_read=later(2) + "T09:00:00Z")
    return data


@pytest.mark.parametrize("change", [lambda d: move(d, 2), withdraw, happen], ids=["move", "withdraw", "happen"])
def test_news_about_a_change_updates_only_that_entry_of_the_feed(tmp_path, files, change):
    before, made = updates(files["feed.xml"]), run(change(DATA), tmp_path)["feed.xml"]
    after = updates(made)
    address = build.SITE + IDS[2] + ".html"
    assert after == before | {address: NEXT_DAY + "T00:00:00Z"}
    found, feed = feed_of(made)
    assert feed.findtext(ATOM + "updated") == NEXT_DAY + "T00:00:00Z"
    assert found[address].findtext(ATOM + "title").startswith("Withdrawn: ") == (change is withdraw)


def test_an_entry_without_the_day_it_was_listed_is_refused(tmp_path):
    data = copy.deepcopy(DATA)
    del data["entries"][0]["listed_on"]
    with pytest.raises(build.BuildError, match="listed_on"):
        run(data, tmp_path)


# ---------- the repository ----------

def test_site_in_the_repository_is_up_to_date(files):
    for name, content in files.items():
        assert (ROOT / "site" / name).read_bytes() == content, f"run tools/build.py: {name}"


def test_readme():
    lines = (ROOT / "README.md").read_text(encoding="utf-8").splitlines()
    assert "draft" not in lines[0].lower()
    text = "\n".join(lines)
    assert DATA["calendar_url"] in text and DATA["feed_url"] in text and MADE_BY in text
