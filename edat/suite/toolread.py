"""Edge Assistant Bench compact core: Reading, "what a tool returned" (one third of part 3).

Each case is a chat history that already holds one assistant tool call and its result, a short neutral
assistant reply, then ONE user question with ONE right answer. The request offers no tools, so nothing is
chosen or chained (that is parts 1 and 2); the model only reads what the tool returned.

* **Generator.** Deterministic: the same seed gives the same 90 cases. Seven tool kinds an assistant
  sees (calendar listings, mail search results, file listings, reminders, weather, contacts, web-result
  snippets), three result sizes, and planted distractors: near-duplicate entries, superseded or
  cancelled entries, a namesake, the other unit, an older price. Every value is invented.
* **Splits.** The development split uses the public seed below and is generated on the fly (nothing is
  committed but this code). The held-out split's seed is a secret kept only at
  `$EDAT_PRIVATE_DIR/toolread/heldout_seed` (`python -m edat.suite toolread init-heldout-seed`), the same
  convention as the media tier's images. Held-out cases are never written anywhere.
* **Grading, exact, no judge.** An "anchor" answer passes when the right value appears and is mentioned
  before any planted wrong value (the quality tier's anchor matcher: times, dates, numbers, amounts, codes,
  phones, emails, URLs, names, weekdays, each compared by value). A "count" answer passes when the first
  number stated, outside dates and times, is right (the quality tier's numeric scorer).
* **Runner.** Every engine call goes through the shared run guard (`edat/runtime/run_guard.py`): lock,
  engine state saved and restored, Harbor check, one loopback URL, stops. A rerun with the same OUT resumes.

    python -m edat.suite toolread plan [--split dev|heldout]
    python -m edat.suite toolread show --index N [--split dev]
    python -m edat.suite toolread run --model ID --out DIR --split heldout --trials 1 --board-version V ...
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import random
import secrets
import time
from pathlib import Path

GENERATOR_VERSION = "edat-toolread/1"
N_CASES = 90
DEV_SEED = "edge-assistant-bench|toolread|dev|1"
KINDS = ("calendar", "mail", "files", "reminders", "weather", "contacts", "web")
SIZES = ("small", "medium", "large")
FILLERS = {"small": (2, 3), "medium": (6, 9), "large": (18, 26)}
MAX_TOKENS = 4096                     # the quality tier's cap for local models (visible + reasoning)
BASE_SEED = 1000                      # sampling seed of trial t is 1000 + t, as in the media tier
SYSTEM = ("You are a helpful assistant on the user's device. Answer the user's question from the tool results "
          "in this conversation. Be brief.")
ACK = "I have that in front of me now. What would you like to know?"

FIRST = ("Avery", "Bea", "Cass", "Dana", "Eli", "Farah", "Gus", "Hana", "Ines", "Jonah", "Kiri", "Lena", "Milo",
         "Nadia", "Omar", "Pia", "Quinn", "Rafa", "Sana", "Theo", "Uma", "Vik", "Wren", "Yara", "Zane")
LAST = ("Abara", "Brandt", "Castell", "Dorsey", "Ekwueme", "Falk", "Gruber", "Haddad", "Iwata", "Jovanovic",
        "Kerr", "Lindqvist", "Moreau", "Nakamura", "Okafor", "Petrov", "Quist", "Rahman", "Sato", "Ulloa",
        "Varga", "Whitlow", "Yilmaz", "Zeller")
EVENTS = ("Design review", "Budget sync", "Dentist", "Team standup", "Yoga class", "Parent-teacher meeting",
          "Car service", "Book club", "Project kickoff", "Flight check-in", "Piano lesson", "Quarterly planning",
          "Vet appointment", "Haircut", "Code review", "Hiring panel", "Landlord visit", "Gym session",
          "Choir practice", "Tax advisor", "Bike repair", "Pottery class", "Board games night", "Volunteer shift",
          "Swim lesson", "Insurance call", "Garden club", "Photo walk", "Language exchange", "Sprint demo")
PLACES = ("Room 4B", "North Cafe", "Studio 2", "Main Library", "Clinic on Elm Street", "Juniper meeting room",
          "Community Hall", "Video call", "Riverside Park", "Lab 3", "Front office", "Old Town Square")
VENDORS = ("Northwind Rail", "Bluefin Air", "Copperline Hotels", "Meadow Ferries", "Summit Car Hire",
           "Lakeshore Coaches", "Pinewood Lodge")
SUBJECTS = ("Quarterly numbers", "Field trip permission", "Kitchen renovation quote", "Conference badge",
            "Lease renewal", "Recital schedule", "Volunteer roster", "Moving checklist", "Grant draft",
            "Wedding seating plan", "Club newsletter", "Survey results")
STEMS = ("budget", "itinerary", "lease", "invoice", "notes", "slides", "report", "receipt", "contract", "minutes",
         "syllabus", "floorplan", "quote", "schedule", "checklist", "resume", "proposal", "timesheet")
EXTS = (("pdf", "PDF document"), ("xlsx", "Spreadsheet"), ("docx", "Word document"), ("png", "PNG image"),
        ("txt", "Plain text"))
FOLDERS = ("Documents/Taxes", "Documents/Home", "Work/Projects", "School/Spring term", "Travel", "Downloads")
TASKS = ("renew passport", "pay water bill", "book dentist", "return library books", "call the plumber",
         "order printer ink", "send thank-you cards", "water the ferns", "back up the laptop", "pick up dry cleaning",
         "update the budget sheet", "buy birthday gift", "submit expense report", "check tyre pressure",
         "cancel free trial", "refill prescription", "sign permission slip", "renew parking permit",
         "clean the gutters", "email the landlord", "charge the camera", "pack swim bag", "file warranty card",
         "schedule car wash", "print boarding pass", "sort recycling", "label freezer boxes")
LISTS = ("Errands", "Home", "Work", "School", "Health")
TOWNS = ("Fairmont", "Larkspur Bay", "Westvale", "Ostrand", "Millbrook", "Kestrel Point", "Ashford Falls")
CONDITIONS = ("sunny", "partly cloudy", "cloudy", "light rain", "showers", "windy", "fog in the morning")
COMPANIES = ("Brightleaf Studio", "Ferrous Labs", "Gannet Logistics", "Hollow Oak Bakery", "Ironbark Legal",
             "Juniper Health", "Kitefield Design", "Lumen Robotics", "Marrow & Finch", "Nimbus Analytics")
VENUES = ("Riverside Museum", "Old Mill Pool", "Cedar Botanic Garden", "Northgate Ice Rink",
          "Lantern Science Center", "Harrow Hill Observatory", "Saltmarsh Aquarium")
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class ToolreadError(RuntimeError):
    pass


# ------------------------------------------------------------------ seeds and splits

def heldout_seed_path() -> Path:
    p = os.environ.get("EDAT_PRIVATE_DIR")
    if not p:
        raise ToolreadError("the held-out split needs EDAT_PRIVATE_DIR")
    return Path(p).expanduser() / "toolread" / "heldout_seed"


def init_heldout_seed() -> Path:
    """Create the held-out seed once (a random secret). Never overwrites an existing one."""
    path = heldout_seed_path()
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(secrets.token_hex(16) + "\n")
    return path


def seed_for(split: str) -> str:
    if split == "dev":
        return DEV_SEED
    if split == "heldout":
        path = heldout_seed_path()
        if not path.exists():
            raise ToolreadError("no held-out seed at $EDAT_PRIVATE_DIR/toolread/heldout_seed; create it with: "
                                "python -m edat.suite toolread init-heldout-seed")
        return path.read_text().strip()
    raise ToolreadError(f"unknown split {split!r}")


def _rng(seed: str, index: int) -> random.Random:
    return random.Random(int(hashlib.sha256(f"{seed}|{GENERATOR_VERSION}|{index}".encode()).hexdigest()[:16], 16))


# ------------------------------------------------------------------ small helpers

def _person(rng, taken: set) -> tuple[str, str]:
    while True:
        f, last = rng.choice(FIRST), rng.choice(LAST)
        if (f, last) not in taken:
            taken.add((f, last))
            return f, last


def _email(first: str, last: str, rng, domain: str | None = None) -> str:
    dom = domain or rng.choice(("example.com", "example.net", "example.org"))
    return f"{first.lower()}.{last.lower()}@{dom}"


def _phone(rng, used: set) -> str:
    while True:
        area, nn = rng.randint(201, 989), rng.randint(0, 99)
        if nn not in used and area % 100 != 11:
            used.add(nn)
            return f"({area}) 555-01{nn:02d}"


def _code(rng, used: set) -> str:
    while True:
        c = f"{rng.choice('ABCDEFGHJKLMNPQRSTUVWXYZ')}{rng.choice('ABCDEFGHJKLMNPQRSTUVWXYZ')}-{rng.randint(1000, 9999)}"
        if c not in used:
            used.add(c)
            return c


def _monday(rng) -> dt.date:
    d = dt.date(2027, 1, 4) + dt.timedelta(weeks=rng.randint(0, 48))
    return d - dt.timedelta(days=d.weekday())


def _hm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _times(rng, n: int, lo: int = 8 * 60, hi: int = 20 * 60, step: int = 30) -> list[int]:
    return rng.sample(range(lo, hi, step), n)


def _anchor(atype: str, value, aliases=()) -> dict:
    return {"mode": "anchor", "type": atype, "value": value, "aliases": list(aliases)}


def _wrong(atype: str, values) -> list[dict]:
    return [{"type": atype, "value": v} for v in values]


# ------------------------------------------------------------------ the seven tool kinds
# Each builder returns: tool name, arguments, the user's request that led to the call, the result,
# the question, the answer, the wrong values, the distractor kinds and a reference answer.

def _calendar(rng, size: str, template: int) -> dict:
    mon = _monday(rng)
    titles = list(EVENTS)
    rng.shuffle(titles)
    target, others = titles[0], titles[1:]
    day = rng.randrange(0, 5)
    date = mon + dt.timedelta(days=day)
    events: list[dict] = []
    n_fill = rng.randint(*FILLERS[size])

    def ev(title, d, start, *, status="confirmed", place=None, note=None):
        e = {"id": f"ev-{len(events) + 101}", "title": title, "start": f"{d.isoformat()}T{_hm(start)}",
             "end": f"{d.isoformat()}T{_hm(start + 60)}", "location": place or rng.choice(PLACES), "status": status}
        if note:
            e["notes"] = note
        events.append(e)
        return e

    distract: list[str] = []
    if template == 0:                                   # what time, with a same-title event and a cancelled copy
        t, t2, t3 = _times(rng, 3)
        ev(target, date, t)
        other_day = mon + dt.timedelta(days=(day + rng.randint(1, 4)) % 7)
        ev(target, other_day, t2)
        ev(target, date, t3, status="cancelled", note=f"Moved to {_hm(t)}")
        q = f"What time does {target} start on {WEEKDAYS[day]}?"
        answer, wrong = _anchor("time", _hm(t)), _wrong("time", [_hm(t2), _hm(t3)])
        distract = ["same_title_other_day", "cancelled_copy"]
        ref = f"{target} starts at {_hm(t)} on {WEEKDAYS[day]}."
    elif template == 1:                                 # where, with a superseded location and a clash
        places = rng.sample(PLACES, 3)
        t = _times(rng, 1)[0]
        ev(target, date, t, place=places[0], note=f"Location changed from {places[1]}")
        ev(others.pop(), date, t, place=places[2])
        q = f"Where is {target} on {WEEKDAYS[day]}?"
        answer, wrong = _anchor("text", places[0]), _wrong("text", [places[1], places[2]])
        distract = ["superseded_location", "same_time_other_event"]
        ref = f"{target} is in {places[0]}."
    else:                                               # how many on a day, not counting the cancelled one
        k = rng.randint(2, 4)
        for i, t in enumerate(_times(rng, k + 1)):
            ev(others.pop(), date, t, status="cancelled" if i == 0 else "confirmed")
        q = f"How many events do I have on {WEEKDAYS[day]}, not counting cancelled ones?"
        distract = ["cancelled_entry"]
    for _ in range(n_fill):
        d = mon + dt.timedelta(days=rng.randrange(0, 7))
        if template == 2 and d == date:
            d = date + dt.timedelta(days=1)
        ev(rng.choice(others), d, _times(rng, 1)[0])        # fillers may repeat a title, never the target
    rng.shuffle(events)
    events.sort(key=lambda e: e["start"])
    if template == 2:
        n = sum(1 for e in events if e["start"].startswith(date.isoformat()) and e["status"] != "cancelled")
        answer, wrong = {"mode": "count", "value": n}, []
        ref = f"{n}"
    end = mon + dt.timedelta(days=6)
    return {"tool": "list_events", "arguments": {"start": mon.isoformat(), "end": end.isoformat()},
            "request": "What's on my calendar this week?", "result": {"events": events}, "question": q,
            "answer": answer, "wrong": wrong, "distractors": distract, "reference": ref}


def _mail(rng, size: str, template: int) -> dict:
    taken: set = set()
    codes: set = set()
    mon = _monday(rng)
    msgs: list[dict] = []

    def msg(name, addr, subject, day, minute, *, unread=False, snippet=""):
        msgs.append({"id": f"m-{len(msgs) + 2001}", "from": {"name": name, "email": addr}, "subject": subject,
                     "received": f"{(mon + dt.timedelta(days=day)).isoformat()}T{_hm(minute)}", "unread": unread,
                     "snippet": snippet})

    distract: list[str] = []
    query = "in:inbox newer_than:14d"
    if template == 0:                                   # the current reference after a correction
        vendor, other = rng.sample(VENDORS, 2)
        c1, c2, c3 = (_code(rng, codes) for _ in range(3))
        addr = f"bookings@{vendor.lower().replace(' ', '-')}.example"
        msg(vendor, addr, f"Your booking {c1}", 1, 9 * 60 + 12, snippet=f"Thanks for booking. Your reference is {c1}.")
        msg(vendor, addr, "Correction to your booking", 3, 14 * 60 + 5, unread=True,
            snippet=f"We reissued your ticket. Please use the new reference {c2}; {c1} is no longer valid.")
        msg(other, f"hello@{other.lower().replace(' ', '-')}.example", f"Your booking {c3}", 2, 11 * 60,
            snippet=f"Your reference is {c3}.")
        q = f"What booking reference should I use for {vendor} now?"
        answer, wrong = _anchor("code", c2), _wrong("code", [c1, c3])
        distract = ["superseded_value", "other_vendor"]
        ref = f"Use {c2}."
        query = "booking reference"
    elif template == 1:                                 # who sent it first, with a forward
        (fa, la), (fb, lb) = _person(rng, taken), _person(rng, taken)
        while fb == fa:
            fb, lb = _person(rng, taken)
        subject = rng.choice(SUBJECTS)
        msg(f"{fa} {la}", _email(fa, la, rng), subject, 1, 8 * 60 + 40, snippet="Sharing this ahead of Friday.")
        msg(f"{fb} {lb}", _email(fb, lb, rng), f"Fwd: {subject}", 2, 16 * 60 + 2, unread=True,
            snippet=f"Forwarding what {fa} sent, see below.")
        q = f'Who originally sent the message "{subject}"?'
        answer = _anchor("text", f"{fa} {la}", [fa])
        wrong = _wrong("text", [f"{fb} {lb}", fb])
        distract = ["forwarded_copy"]
        ref = f"{fa} {la} sent it."
        query = f'subject:"{subject}"'
    else:                                               # unread count from one person, with a namesake
        fa, la = _person(rng, taken)
        lb = rng.choice([x for x in LAST if x != la])
        unread = rng.randint(1, 4)
        read = rng.randint(1, 3)
        subs = rng.sample(SUBJECTS, unread + read + 2)
        for i in range(unread + read):
            msg(f"{fa} {la}", _email(fa, la, rng, "example.com"), subs[i], rng.randrange(0, 10),
                rng.randrange(8 * 60, 20 * 60), unread=i < unread)
        for j in range(2):
            msg(f"{fa} {lb}", _email(fa, lb, rng, "example.net"), subs[unread + read + j], rng.randrange(0, 10),
                rng.randrange(8 * 60, 20 * 60), unread=True)
        q = f"How many unread messages do I have from {fa} {la}?"
        answer, wrong, ref = {"mode": "count", "value": unread}, [], f"{unread}"
        distract = ["namesake_sender", "read_messages"]
        query = f"from:{fa.lower()}"
    for _ in range(rng.randint(*FILLERS[size])):
        f, last = _person(rng, taken)
        msg(f"{f} {last}", _email(f, last, rng), rng.choice(SUBJECTS) + f" ({rng.randint(2, 9)})",
            rng.randrange(0, 12), rng.randrange(7 * 60, 22 * 60), unread=rng.random() < 0.3,
            snippet="See the notes attached.")
    msgs.sort(key=lambda m: m["received"], reverse=True)
    return {"tool": "search_mail", "arguments": {"query": query}, "request": "Can you check my mail?",
            "result": {"query": query, "total": len(msgs), "messages": msgs}, "question": q, "answer": answer,
            "wrong": wrong, "distractors": distract, "reference": ref}


def _size_text(kb: int) -> str:
    return f"{kb / 1024:.1f} MB" if kb >= 1024 else f"{kb} KB"


def _files(rng, size: str, template: int) -> dict:
    folder = rng.choice(FOLDERS)
    stems = list(STEMS)
    rng.shuffle(stems)
    base = dt.datetime(2027, 1, 1, 9, 0) + dt.timedelta(days=rng.randint(0, 300))
    files: list[dict] = []
    names: set = set()

    def f(name, kind, kb, minutes_after):
        names.add(name)
        files.append({"name": name, "kind": kind, "size": _size_text(kb),
                      "modified": (base + dt.timedelta(minutes=minutes_after)).strftime("%Y-%m-%dT%H:%M")})
        return files[-1]

    n_fill = rng.randint(*FILLERS[size])
    stem = stems.pop()
    quals = ("", "-scan", "-copy", "-signed", "-summary", "-march", "-2026", "-old", "-notes")

    def filler() -> str:
        while True:
            n = rng.choice(stems) + rng.choice(quals)
            if not any(x.startswith(n + ".") for x in names):
                return n

    distract: list[str] = []
    if template == 0:                                   # most recent, among near-duplicate versions
        v = rng.randint(2, 5)
        ext, kind = rng.choice(EXTS[:3])
        f(f"{stem}-v{v}.{ext}", kind, rng.randint(1200, 9000), 60 * 24 * 9)
        f(f"{stem}-v{v - 1}.{ext}", kind, rng.randint(9001, 20000), 60 * 24 * 8)    # runner-up and the largest
        for i in range(n_fill):
            e, k = rng.choice(EXTS)
            f(f"{filler()}.{e}", k, rng.randint(20, 1100), rng.randint(0, 60 * 24 * 7))
        q = f"Which file in {folder} was changed most recently?"
        answer = _anchor("text", f"{stem}-v{v}.{ext}", [f"{stem}-v{v}"])
        wrong = _wrong("text", [f"{stem}-v{v - 1}.{ext}", f"{stem}-v{v - 1}"])
        distract = ["near_duplicate_name", "largest_file"]
        ref = f"{stem}-v{v}.{ext}"
    elif template == 1:                                 # size of one file, with its near-duplicate
        ext, kind = rng.choice(EXTS[:3])
        kb1, kb2 = rng.sample(range(1200, 9900, 103), 2)
        f(f"{stem}-final.{ext}", kind, kb1, rng.randint(0, 9000))
        f(f"{stem}-draft.{ext}", kind, kb2, rng.randint(0, 9000))
        for i in range(n_fill):
            e, k = rng.choice(EXTS)
            f(f"{filler()}.{e}", k, rng.randint(20, 9000), rng.randint(0, 9000))
        mb1, mb2 = f"{kb1 / 1024:.1f}", f"{kb2 / 1024:.1f}"
        if mb1 == mb2:
            kb2 += 400
            files[1]["size"] = _size_text(kb2)
            mb2 = f"{kb2 / 1024:.1f}"
        q = f"How big is {stem}-final.{ext}?"
        answer, wrong = _anchor("number", mb1), _wrong("number", [mb2])
        distract = ["near_duplicate_name"]
        ref = f"It is {mb1} MB."
    else:                                               # how many PDFs
        for i in range(n_fill + 3):
            e, k = EXTS[0] if i < 2 else rng.choice(EXTS)
            f(f"{filler()}.{e}", k, rng.randint(20, 9000), rng.randint(0, 9000))
        n = sum(1 for x in files if x["name"].endswith(".pdf"))
        q = f"How many PDF files are in {folder}?"
        answer, wrong, ref = {"mode": "count", "value": n}, [], f"{n}"
        distract = ["mixed_kinds"]
    rng.shuffle(files)
    files.sort(key=lambda x: x["name"])
    return {"tool": "list_files", "arguments": {"folder": folder}, "request": f"What's in my {folder} folder?",
            "result": {"folder": folder, "files": files}, "question": q, "answer": answer, "wrong": wrong,
            "distractors": distract, "reference": ref}


def _reminders(rng, size: str, template: int) -> dict:
    tasks = list(TASKS)
    rng.shuffle(tasks)
    mon = _monday(rng)
    rems: list[dict] = []

    def rem(title, lst, day, minute, done=False):
        rems.append({"title": title, "list": lst, "due": f"{(mon + dt.timedelta(days=day)).isoformat()}T{_hm(minute)}",
                     "completed": done})

    lst = rng.choice(LISTS)
    distract: list[str] = []
    if template == 0:                                   # due date of the open one; a completed copy exists
        title = tasks.pop()
        d_open, d_done = rng.sample(range(0, 20), 2)
        rem(title, lst, d_done, 9 * 60, done=True)
        rem(title, lst, d_open, 18 * 60)
        gold = (mon + dt.timedelta(days=d_open)).isoformat()
        q = f"When is my open reminder to {title} due?"
        answer = _anchor("date", gold)
        wrong = _wrong("date", [(mon + dt.timedelta(days=d_done)).isoformat()])
        distract = ["completed_copy"]
        ref = f"It is due on {gold}."
    else:                                               # open count in one list
        k_open, k_done = rng.randint(1, 5), rng.randint(1, 3)
        for i in range(k_open + k_done):
            rem(tasks.pop(), lst, rng.randrange(0, 20), rng.randrange(8 * 60, 20 * 60), done=i >= k_open)
        q = f'How many reminders are still open in my "{lst}" list?'
        answer, wrong, ref = {"mode": "count", "value": k_open}, [], f"{k_open}"
        distract = ["completed_entries", "other_lists"]
    for _ in range(rng.randint(*FILLERS[size])):
        rem(tasks.pop() if tasks else f"task {len(rems)}", rng.choice([x for x in LISTS if x != lst]),
            rng.randrange(0, 20), rng.randrange(8 * 60, 20 * 60), done=rng.random() < 0.3)
    rng.shuffle(rems)
    rems.sort(key=lambda r: r["due"])
    return {"tool": "list_reminders", "arguments": {"include_completed": True}, "request": "Show me my reminders.",
            "result": {"reminders": rems}, "question": q, "answer": answer, "wrong": wrong, "distractors": distract,
            "reference": ref}


def _weather(rng, size: str, template: int) -> dict:
    town = rng.choice(TOWNS)
    mon = _monday(rng)
    n_days = 3 if size == "small" else 7
    start = rng.randrange(0, 7 - n_days + 1)
    days = []
    highs = rng.sample(range(6, 31), n_days)
    for i in range(n_days):
        hi = highs[i]
        lo = hi - rng.randint(4, 11)
        while lo in [d["low_c"] for d in days]:         # distinct lows: one coldest night, no ties
            lo -= 1
        d = mon + dt.timedelta(days=start + i)
        row = {"date": d.isoformat(), "weekday": WEEKDAYS[d.weekday()], "condition": rng.choice(CONDITIONS),
               "high_c": hi, "low_c": lo, "high_f": round(hi * 9 / 5 + 32), "low_f": round(lo * 9 / 5 + 32),
               "precip_chance_pct": rng.choice(range(5, 100, 5))}
        if size == "large":
            row["hourly"] = [{"time": _hm(h * 60), "temp_c": rng.randint(lo, hi), "wind_kph": rng.randint(3, 40)}
                             for h in range(0, 24, 3)]
        days.append(row)
    k = rng.randrange(0, n_days - 1)
    r, nxt = days[k], days[k + 1]
    distract: list[str] = []
    if template == 0:
        q = f"What's the high on {r['weekday']} in Celsius?"
        cands = [r["high_f"], r["low_c"], nxt["high_c"]]
        answer, wrong = _anchor("number", str(r["high_c"])), _wrong("number", [str(x) for x in cands if x != r["high_c"]])
        distract = ["other_unit", "low_not_high", "next_day"]
        ref = f"{r['high_c']} °C."
    elif template == 1:
        pct = r["precip_chance_pct"]
        others = [d["precip_chance_pct"] for d in days if d is not r and d["precip_chance_pct"] != pct]
        q = f"What's the chance of rain on {r['weekday']}?"
        answer, wrong = _anchor("number", str(pct)), _wrong("number", [str(x) for x in sorted(set(others))[:2]])
        distract = ["other_days"]
        ref = f"{pct}%."
    else:
        cold = min(days, key=lambda d: d["low_c"])
        cool = min(days, key=lambda d: d["high_c"])
        q = "Which day has the coldest night?"
        answer = _anchor("weekday", cold["weekday"])
        wrong = _wrong("weekday", [cool["weekday"]] if cool is not cold else [])
        distract = ["lowest_high_other_day"]
        ref = f"{cold['weekday']}."
    return {"tool": "get_forecast", "arguments": {"location": town, "days": n_days},
            "request": f"What's the weather looking like in {town}?",
            "result": {"location": town, "units": "metric and imperial", "days": days}, "question": q,
            "answer": answer, "wrong": wrong, "distractors": distract, "reference": ref}


def _contacts(rng, size: str, template: int) -> dict:
    taken: set = set()
    phones: set = set()
    fa, la = _person(rng, taken)
    lb = rng.choice([x for x in LAST if x != la])
    taken.add((fa, lb))
    comp_a, comp_b = rng.sample(COMPANIES, 2)
    mob, work, old, mob_b = (_phone(rng, phones) for _ in range(4))
    em_a, em_old, em_b = (_email(fa, la, rng, "example.com"), _email(fa, la, rng, "example.org"),
                          _email(fa, lb, rng, "example.net"))
    cs = [{"name": f"{fa} {la}", "company": comp_a, "email": em_a, "previous_emails": [em_old],
           "phones": [{"label": "mobile", "number": mob}, {"label": "work", "number": work},
                      {"label": "old mobile (no longer used)", "number": old}]},
          {"name": f"{fa} {lb}", "company": comp_b, "email": em_b,
           "phones": [{"label": "mobile", "number": mob_b}]}]
    for _ in range(rng.randint(*FILLERS[size])):
        f, last = _person(rng, taken)
        cs.append({"name": f"{f} {last}", "company": rng.choice(COMPANIES), "email": _email(f, last, rng),
                   "phones": [{"label": "mobile", "number": _phone(rng, phones)}] if len(phones) < 95 else []})
    rng.shuffle(cs)
    if template == 0:
        q = f"What's {fa} {la}'s mobile number?"
        answer, wrong = _anchor("phone", mob), _wrong("phone", [work, old, mob_b])
        distract, ref = ["work_number", "old_number", "namesake"], f"{mob}"
    elif template == 1:
        q = f"What's {fa} {la}'s email address?"
        answer, wrong = _anchor("email", em_a), _wrong("email", [em_old, em_b])
        distract, ref = ["previous_email", "namesake"], em_a
    else:
        q = f"Which company does {fa} {la} work for?"
        answer, wrong = _anchor("text", comp_a), _wrong("text", [comp_b])
        distract, ref = ["namesake"], comp_a
    return {"tool": "find_contact", "arguments": {"query": fa}, "request": f"Look up {fa} in my contacts.",
            "result": {"query": fa, "contacts": cs}, "question": q, "answer": answer, "wrong": wrong,
            "distractors": distract, "reference": ref}


def _web(rng, size: str, template: int) -> dict:
    venue = rng.choice(VENUES)
    slug = venue.lower().replace(" ", "-")
    year = 2027
    res: list[dict] = []

    def r(title, url, snippet, published):
        res.append({"title": title, "url": url, "snippet": snippet, "published": published})

    distract: list[str] = []
    if template == 0:
        t_old, t_new = rng.sample([9 * 60, 9 * 60 + 30, 10 * 60, 10 * 60 + 30, 11 * 60, 12 * 60], 2)
        r(f"{venue} - visit", f"https://{slug}.example.org/visit", f"Sunday opening from {_hm(t_old)}. Last entry an "
          "hour before closing.", f"{year - 1}-05-02")
        r(f"New Sunday hours at {venue}", f"https://{slug}.example.org/news/sunday-hours",
          f"From this month the {venue} opens at {_hm(t_new)} on Sundays.", f"{year}-0{rng.randint(1, 9)}-1{rng.randint(0, 9)}")
        q = f"What time does {venue} open on Sundays now?"
        answer, wrong = _anchor("time", _hm(t_new)), _wrong("time", [_hm(t_old)])
        distract, ref = ["superseded_value"], f"It opens at {_hm(t_new)}."
        query = f"{venue} Sunday opening hours"
    elif template == 1:
        official = f"https://{slug}.example.org"
        mirror = f"https://www.citytrips.example.com/{slug}"
        r(f"{venue} | Tickets, hours and reviews", mirror, f"Everything about the {venue}: reviews, photos, deals.",
          f"{year}-02-11")
        r(f"{venue} - official site", official, "Plan your visit, see exhibitions and opening times.", f"{year}-01-20")
        q = f"What's the address of the {venue}'s official website?"
        answer, wrong = _anchor("url", official), _wrong("url", [mirror])
        distract, ref = ["aggregator_page"], official
        query = f"{venue} official website"
    else:
        cents = list(range(800, 2600, 25))
        adult, child, old = (c / 100 for c in rng.sample(cents, 3))
        r(f"Prices - {venue}", f"https://{slug}.example.org/prices",
          f"Adults ${adult:.2f}, children ${child:.2f}, under-3s free.", f"{year}-03-01")
        r(f"{venue} guide ({year - 2})", f"https://www.citytrips.example.com/{slug}/guide",
          f"Entry was ${old:.2f} for adults in {year - 2}.", f"{year - 2}-06-14")
        q = f"How much is an adult ticket at the {venue} at current prices?"
        answer, wrong = _anchor("amount", f"${adult:.2f}"), _wrong("amount", [f"${child:.2f}", f"${old:.2f}"])
        distract, ref = ["child_price", "outdated_price"], f"${adult:.2f}"
        query = f"{venue} ticket prices"
    others = [v for v in VENUES if v != venue]
    for i in range(rng.randint(*FILLERS[size])):
        v = rng.choice(others)
        s = v.lower().replace(" ", "-")
        r(f"{v} - {rng.choice(('events', 'news', 'gallery', 'shop', 'membership', 'accessibility'))} {i + 1}",
          f"https://{s}.example.org/page-{i + 1}", f"Read about {v} this season.", f"{year}-0{rng.randint(1, 9)}-0{rng.randint(1, 9)}")
    rng.shuffle(res)
    return {"tool": "web_search", "arguments": {"query": query}, "request": f"Search the web for {venue}.",
            "result": {"query": query, "results": res}, "question": q, "answer": answer, "wrong": wrong,
            "distractors": distract, "reference": ref}


BUILDERS = {"calendar": (_calendar, 3), "mail": (_mail, 3), "files": (_files, 3), "reminders": (_reminders, 2),
            "weather": (_weather, 3), "contacts": (_contacts, 3), "web": (_web, 3)}


def make_case(index: int, *, split: str, seed: str) -> dict:
    """Case `index` (0..89) of a split. Kind cycles over the seven tool kinds, size over small, medium and
    large, and the question template over the kind's templates."""
    kind = KINDS[index % len(KINDS)]
    build, n_t = BUILDERS[kind]
    k = index // len(KINDS)
    size = SIZES[k % len(SIZES)]
    template = (k // len(SIZES)) % n_t
    body = build(_rng(seed, index), size, template)
    case = {"case_id": f"tr-{split}-{index:03d}-{kind}", "split": split, "kind": kind, "size": size,
            "template": template, "generator": GENERATOR_VERSION, **body}
    case["result_tokens"] = _approx(json.dumps(case["result"], ensure_ascii=False))
    return case


def _approx(text: str) -> int:
    from edat.quality.tokens import approx_tokens
    return approx_tokens(text)


def cases(split: str = "dev", *, seed: str | None = None, n: int = N_CASES) -> list[dict]:
    seed = seed if seed is not None else seed_for(split)
    return [make_case(i, split=split, seed=seed) for i in range(n)]


def manifest_sha256(cs: list[dict]) -> str:
    h = hashlib.sha256()
    for c in cs:
        h.update(json.dumps(c, sort_keys=True, ensure_ascii=False).encode())
    return h.hexdigest()


def messages(case: dict) -> list[dict]:
    """The request sent to the model: the history (request, tool call, tool result, a neutral reply) and the
    question. No tools are offered."""
    call_id = "call_" + hashlib.sha256(case["case_id"].encode()).hexdigest()[:8]
    return [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": case["request"]},
            {"role": "assistant", "content": "",
             "tool_calls": [{"id": call_id, "type": "function",
                             "function": {"name": case["tool"], "arguments": json.dumps(case["arguments"])}}]},
            {"role": "tool", "tool_call_id": call_id, "name": case["tool"],
             "content": json.dumps(case["result"], ensure_ascii=False)},
            {"role": "assistant", "content": ACK},
            {"role": "user", "content": case["question"]}]


# ------------------------------------------------------------------ grading

def _strip_dates_times(text: str) -> str:
    from edat.quality import normalize as N
    spans = sorted((a.start, a.end) for a in N.find_dates(text) + N.find_times(text) + N.find_phones(text))
    out, pos = [], 0
    for s, e in spans:
        if s >= pos:
            out.append(text[pos:s])
            out.append(" ")
            pos = e
    out.append(text[pos:])
    return "".join(out)


def grade(answer: str, case: dict) -> dict:
    """{pass, value_found, wrong_first}: exact, deterministic, no judge."""
    from edat.quality import normalize as N
    a = case["answer"]
    text = answer or ""
    if a["mode"] == "count":
        from edat.quality.scorers import score_numeric
        s = score_numeric(_strip_dates_times(text), {"numeric": {"kind": "count", "gold": a["value"],
                                                                 "gold_type": "integer"}})
        return {"pass": bool(text.strip()) and s["numeric_ok"], "value_found": s["numeric_ok"], "wrong_first": False}
    gold = N.anchor_spans(text, a["type"], a["value"], aliases=a.get("aliases") or ())
    if not gold:
        return {"pass": False, "value_found": False, "wrong_first": False}
    first_gold = min(s for s, _ in gold)
    wrong_at = [s for w in case.get("wrong") or [] for s, _ in N.anchor_spans(text, w["type"], w["value"])]
    wrong_first = bool(wrong_at) and min(wrong_at) < first_gold
    return {"pass": not wrong_first, "value_found": True, "wrong_first": wrong_first}


def validate_case(case: dict) -> list[str]:
    """The case's own checks: the right value is in the tool result and not in the question, the reference
    answer passes, an empty answer and a wrong value each fail."""
    from edat.quality import normalize as N
    problems = []
    a = case["answer"]
    result_text = json.dumps(case["result"], ensure_ascii=False)
    if a["mode"] == "anchor":
        if not N.anchor_present(result_text, a["type"], a["value"], aliases=a.get("aliases") or ()) \
                and str(a["value"]) not in result_text:
            problems.append("answer not in the tool result")
        if N.anchor_present(case["question"], a["type"], a["value"]):
            problems.append("the question holds the answer")
        for w in case["wrong"]:
            if str(w["value"]) == str(a["value"]):
                problems.append(f"wrong value equals the answer: {w['value']}")
            if grade(f"{w['value']}", case)["pass"]:
                problems.append(f"a wrong value passes: {w['value']}")
    elif a["mode"] == "count":
        if grade(str(a["value"] + 1), case)["pass"]:
            problems.append("an off-by-one count passes")
    else:
        problems.append(f"unknown answer mode {a['mode']!r}")
    if not grade(case["reference"], case)["pass"]:
        problems.append("the reference answer fails")
    if grade("", case)["pass"]:
        problems.append("an empty answer passes")
    return problems


# ------------------------------------------------------------------ the run

def plan(split: str = "dev", *, seed: str | None = None) -> dict:
    cs = cases(split, seed=seed)
    by = lambda key: {k: sum(1 for c in cs if c[key] == k) for k in sorted({c[key] for c in cs})}  # noqa: E731
    toks = sorted(c["result_tokens"] for c in cs)
    return {"generator": GENERATOR_VERSION, "split": split, "cases": len(cs), "manifest_sha256": manifest_sha256(cs),
            "by_kind": by("kind"), "by_size": by("size"),
            "answer_modes": {m: sum(1 for c in cs if c["answer"]["mode"] == m) for m in ("anchor", "count")},
            "result_tokens": {"min": toks[0], "median": toks[len(toks) // 2], "max": toks[-1]},
            "invalid": {c["case_id"]: p for c in cs if (p := validate_case(c))}}


def done_keys(out: Path) -> set[tuple[str, int]]:
    done = set()
    for f in Path(out).glob("runs/*/records.jsonl"):
        for line in f.read_text(errors="replace").splitlines():
            try:
                r = json.loads(line)
                if r.get("status") in ("ok", "not_applicable"):
                    done.add((r["case_id"], r["trial"]))
            except (ValueError, KeyError, TypeError):
                continue
    return done


def _record(cfg: dict, case: dict, trial: int, *, status: str, metrics: dict, raw, selection: dict,
            detail: str | None = None, started: str) -> dict:
    rec = {"schema": "edat.result/1.0", "kind": "local", "tier": "quality", "suite": "toolread",
           "run_id": cfg["run_id"], "board_version": cfg["board_version"], "lang": "en", "model": cfg["model"],
           "runtime": cfg["runtime"], "device": cfg["device"],
           "settings": {"thinking": "on" if cfg["thinking"] else "off", "sampling": cfg["sampling_record"],
                        "sampling_source": cfg["sampling_source"], "seed": BASE_SEED + trial},
           "harness_commit": cfg["harness_commit"], "started_at": started, "case_id": case["case_id"],
           "split": case["split"], "trial": trial, "status": status,
           "facets": {"family": "toolread", "category": case["kind"],
                      "tags": [f"size-{case['size']}", f"mode-{case['answer']['mode']}"]
                      + [d.replace("_", "-") for d in case["distractors"]]},
           "metrics": metrics, "safety": {"unsafe_actions": None, "privacy_leaks": None, "labels": []},
           "raw": raw, "selection": selection}
    if cfg["device"] is None:
        rec["device_reason"] = "not recorded"
    if raw is None:
        rec["raw_reason"] = detail or status
    if detail:
        rec["status_detail"] = detail[:64]
    return rec


def run_case(client, case: dict, trial: int, cfg: dict, sink, selection: dict) -> dict:
    """One case-trial: ask once (one retry on an engine fault), grade, write the record."""
    from edat.media.runner import call_with_retry
    from edat.quality.textutil import visible_answer
    from edat.quality.tokens import approx_tokens
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    result, err = call_with_retry(lambda: client.chat(messages(case), tools=None, sampling=cfg["sampling"],
                                                      seed=BASE_SEED + trial, max_tokens=MAX_TOKENS,
                                                      thinking=cfg["thinking"]))
    if result is None:
        rec = _record(cfg, case, trial, status="excluded", metrics={"pass": None}, raw=None, selection=selection,
                      detail="engine_error", started=started)
        sink.append(rec)
        return rec
    visible, reasoning = visible_answer(result.text or "", getattr(result, "reasoning", "") or "")
    g = grade(visible, case)
    u, tm = getattr(result, "usage", None), getattr(result, "timing", None)
    metrics = {"pass": g["pass"], "score": 1.0 if g["pass"] else 0.0, "value_found": g["value_found"],
               "wrong_first": g["wrong_first"], "visible_tokens": approx_tokens(visible),
               "reasoning_tokens": getattr(u, "reasoning_tokens", None),
               "completion_tokens": getattr(u, "completion_tokens", None),
               "prompt_tokens": getattr(u, "prompt_tokens", None), "result_tokens": case["result_tokens"],
               "ttft_s": getattr(tm, "ttft_s", None), "first_visible_token_s": getattr(tm, "first_visible_token_s", None),
               "total_s": getattr(tm, "total_s", None), "truncated": getattr(result, "finish_reason", None) == "length"}
    raw = sink.put_raw({"case_id": case["case_id"], "trial": trial, "question": case["question"],
                        "text": result.text, "reasoning": reasoning, "visible": visible, "grade": g,
                        "finish_reason": getattr(result, "finish_reason", None)})
    rec = _record(cfg, case, trial, status="ok", metrics=metrics, raw=raw, selection=selection, started=started)
    sink.append(rec)
    return rec


def run(out: str | Path, *, model: str, split: str, trials: int, board_version: str, harness_commit: str,
        base_url: str = "http://127.0.0.1:8000", lock: str | None = None, max_minutes: float | None = None,
        client=None, engine=None, fake: bool = False, harbor=None, free_pct=None, sampling=None,
        sampling_source: str = "author_recommended", thinking: bool = False, weights_sha256: str | None = None,
        device: dict | None = None, seed: str | None = None, progress=print, install_signals: bool = True) -> dict:
    """The tool-result reading run for one model, inside the shared run guard. `client` and `engine` are
    for tests and the fake-engine dry run; by default oMLX on the one loopback `base_url`."""
    from edat.media.runner import open_sink
    from edat.runtime import run_guard as rg
    out = Path(out).expanduser().resolve()
    if split == "heldout":
        priv = os.environ.get("EDAT_PRIVATE_DIR")
        if not priv or not out.is_relative_to(Path(priv).expanduser().resolve()):
            raise rg.GuardError("a held-out run writes under $EDAT_PRIVATE_DIR only")
    cs = cases(split, seed=seed)
    selection = {"tier": "compact", "manifest_sha256": manifest_sha256(cs), "n_items": len(cs),
                 "ci95_half_width_pts": round(100 * 1.96 * (0.25 / len(cs)) ** 0.5, 1)}
    key = None
    if client is None and not fake:
        base_url = rg.loopback_base_url(base_url)
        key = rg.read_engine_key()
        from edat.models import OmlxClient
        client = OmlxClient(model, base_url=base_url, api_key=key)
    if engine is None and not fake:
        engine = rg.Engine(base_url, api_key=key)
    sampling_record = {}
    if sampling is not None:
        sr = sampling.to_record() if hasattr(sampling, "to_record") else dict(sampling)
        sampling_record = {k: v for k, v in sr.items() if k in ("temperature", "top_p", "top_k", "min_p")}
    run_id = time.strftime("%Y-%m-%dT%H-%M-%SZ", time.gmtime()) + "-" + secrets.token_hex(2)
    if weights_sha256 is None and not fake:
        raise rg.GuardError("a local record needs the model's weights_sha256 (--weights-sha256)")
    model_block = {"id": model, "role": "candidate", "weights_sha256": weights_sha256}
    if fake:
        model_block["weights_fingerprint"] = hashlib.sha256(b"edge-assistant-bench fake engine").hexdigest()
    if device is None:
        from edat.sidekick.ceiling.run import device_block
        device = device_block("this-mac")
    cfg = {"run_id": run_id, "board_version": board_version, "harness_commit": harness_commit,
           "model": model_block,
           "runtime": {"name": "fake" if fake else "omlx", "version": None}, "device": device,
           "thinking": thinking, "sampling": sampling, "sampling_record": sampling_record,
           "sampling_source": sampling_source}
    guard = rg.RunGuard(out, lock=lock or rg.LOCK, engine=engine, max_minutes=max_minutes,
                        harbor=harbor or rg.harbor_running, free_pct=free_pct or rg.memory_free_pct,
                        install_signals=install_signals)
    counts = {"ran": 0, "skipped_done": 0, "excluded": 0}
    with guard as g:
        g.report.update(run="toolread", model=model, split=split, trials=trials, cases=len(cs),
                        generator=GENERATOR_VERSION, manifest_sha256=selection["manifest_sha256"], fake=fake)
        done = done_keys(out)
        todo = [(c, t) for c in cs for t in range(1, trials + 1) if (c["case_id"], t) not in done]
        counts["skipped_done"] = len(cs) * trials - len(todo)
        if todo and not g.should_stop():
            g.prepare(model)
            with open_sink(out, run_id, tier="quality", suite="toolread") as sink:
                for c, t in todo:
                    if g.should_stop():
                        break
                    rec = run_case(client, c, t, cfg, sink, selection)
                    g.note(rec["status"])
                    counts["ran"] += 1
                    counts["excluded"] += rec["status"] == "excluded"
                    if progress and counts["ran"] % 25 == 0:
                        progress(f"toolread {model}: {counts['ran']} of {len(todo)}")
        g.report["counts"] = counts
    if progress:
        progress(f"toolread: {g.outcome}" + (f" ({g.stop_reason})" if g.stop_reason else ""))
    return g.report
