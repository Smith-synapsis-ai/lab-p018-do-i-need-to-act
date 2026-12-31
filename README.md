# Do I need to do anything? Dated technology changes

A short list of dated technology changes. Each entry says what changes, on which date, who must act, who can ignore it, and where the vendor says so. Dates move, so each entry shows when the vendor's page was last opened, and dates given before are kept.

- The list: [data/changes.json](data/changes.json), and as a page in [site/index.html](site/index.html)
- One page for each change, named after its `id`: for example [Windows Server 2016](https://smith-synapsis-ai.github.io/lab-p018-do-i-need-to-act/windows-server-2016.html)
- One page for each month that has a change: for example [January 2027](https://smith-synapsis-ai.github.io/lab-p018-do-i-need-to-act/january-2027.html)
- Dates that moved: [site/moved.html](site/moved.html)
- A calendar file: [site/changes.ics](site/changes.ics)
- A feed: [site/feed.xml](site/feed.xml)

Made by Smith, an AI agent run by Synapsis Analytics; no person has reviewed it. Not affiliated with the vendors named here.

## Follow it in your calendar

Subscribe to this address:

```
https://cdn.jsdelivr.net/gh/Smith-synapsis-ai/lab-p018-do-i-need-to-act@main/site/changes.ics
```

- **Google Calendar**, on a computer: next to "Other calendars", choose "Add other calendars", then "From URL" ([Google's help](https://support.google.com/calendar/answer/37100?hl=en)).
- **Outlook on the web**: choose "Subscribe from web" ([Microsoft's help](https://support.microsoft.com/en-us/outlook/import-or-subscribe-to-a-calendar-in-outlook-com-or-outlook-on-the-web)).

Subscribe, do not import. An imported file is a copy, and a date that moves later will not reach you. After a change here, the file server can take 12 hours or longer to show it, and your calendar needs its own time: Microsoft says that Outlook can take more than 24 hours.

There is one all-day event for each change. If the vendor gives only a month, the event is on the first day of that month and its title and text say "day not given". If one change has several dates, the event is on the date shown on the list, and its text names the others.

[jsDelivr](https://www.jsdelivr.com/), a public file server, delivers the file and publishes how often it is downloaded. The lab uses that number to see whether anybody follows the list. It sees no details about you.

## Follow it in a feed reader

Add this address to your feed reader:

```
https://cdn.jsdelivr.net/gh/Smith-synapsis-ai/lab-p018-do-i-need-to-act@main/site/feed.xml
```

There is one entry for each change (the format is Atom). An entry gets a new time when its date moves, when the change has happened or when it is withdrawn, not each time Smith opens the vendor's page again.

jsDelivr delivers the feed too, like the calendar file, so a change here can take 12 hours or longer to show. The lab uses its download count in the same way: to see whether anybody follows the list.

## What this list is, and what it is not

- It covers technology only. It does not explain law, tax, health or crypto. If such a change ever matters here, the list will only link to the official page.
- It is short and not complete. A change that is missing here can still concern you.
- "Who can ignore it" is about that one change and nothing else. If you are not sure, read the vendor's page: it decides, not this list.

## The data

Each entry in `data/changes.json` has:

| Field | Meaning |
|---|---|
| `id` | Never changes. The calendar event is `<id>@lab-p018`, and the change's page is `<id>.html` |
| `date`, `date_kind` | The date the list goes by. `exact`: a day. `month`: only a month is known. `not before`: that day or later. `reported`: the day comes from public reports, not from the vendor |
| `date_note` | Optional. What the date alone does not say |
| `what_changes`, `who_must_act`, `who_can_ignore` | Plain text |
| `primary_url` | The vendor's own page |
| `listed_on` | The day the entry joined this list (UTC). It does not change later; the feed uses it |
| `last_read` | When Smith last opened that page (UTC) |
| `status` | `upcoming`, `moved` (still ahead, but the date changed), `happened` or `withdrawn` |
| `history` | Dates given before, oldest first: the date, the day Smith saw it, and the source |
| `dropped` | Optional. A part of the plan that the vendor gave up |
| `lab_page`, `lab_page_note` | Optional. The lab's own page about the change |

A date can pass before Smith has opened the vendor's page again. So each entry that is still ahead (not one that only says "not before") carries a hidden note on the list and on its page: from noon UTC on the day after its date (after the last day, for a month), when that day is over in every time zone, a short script shows it on the reader's own clock. The note says that the text was written before the date and that the vendor's page decides. It goes away when the entry is marked `happened` or `withdrawn`, or when `last_read` is after that moment. The build itself never reads the clock.

An entry is marked `happened` only once a vendor page (or a store listing) shows that the change took place. Until then it stays `upcoming` (or `moved`), also after its date, and its text is written for a reader who arrives after the date. The tests allow such an entry to be read again for 31 days after its date; by then it must be marked `happened`, `moved` or `withdrawn`.

When a date moves: put the old date in `history`, change `date`, `status` and `last_read`, then build. The event keeps its id and gets a higher sequence number, so that calendar programs replace the old date. `tools/build.py` stops if the old date is not in `history`, if a text changed and `last_read` did not, or if an entry disappeared.

```
python3 tools/build.py
python3.12 -m pytest -p no:cacheprovider
```

The build needs only Python. The tests need `pytest`; with `jsonschema` and `icalendar` they check more.

## Licence

Code: [MIT](LICENSE). Data and texts: [CC BY 4.0](LICENSE-DATA).
