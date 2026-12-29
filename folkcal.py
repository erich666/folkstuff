#!/usr/bin/env python3
"""
folkcal.py - build a WMBR-style "concert report" for Boston-area folk & trad music.

Run:   python folkcal.py            (writes index.html, events.json, events.ics next to this file)
       python folkcal.py --days 45  (list only 45 days ahead; default: everything the venues list)
       python folkcal.py --open     (also open the page in your browser)

Uses only the Python standard library. Each venue has its own small reader function
below; if a venue changes its site, only that function needs fixing, and the page
still builds from the others (failures are noted at the bottom of the page).
"""
import argparse, datetime as dt, html, http.client, json, os, re, sys, time as clock
import urllib.error, urllib.parse, urllib.request, webbrowser
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    TZ = ZoneInfo("America/New_York")
except Exception:  # Windows without the tzdata package: fall back to a fixed-offset guess
    TZ = None

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) folkcal/1.0 (personal concert calendar)"
OUT = Path(__file__).resolve().parent


def now():
    return dt.datetime.now(TZ) if TZ else dt.datetime.now()


TODAY = now().date()


RETRY_WAITS = (3, 10)  # seconds to wait before the second and third tries
_down = set()          # sites that failed every try: later pages there get just one


def fetch(url, data=None, expect=None):
    """Read a page (a POST if data is given). A timeout, dropped connection, or "busy" answer
    (429 or 5xx) is often over in seconds, so try again; other errors, such as 404, are final.
    A page without the text in expect (a "please wait" page, say) counts as busy too."""
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA})
    host = urllib.parse.urlsplit(url).netloc
    waits = () if host in _down else RETRY_WAITS
    for wait in (*waits, None):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
            if expect and expect.encode() not in raw:
                text = clean(re.sub(r"(?s)<(script|style)[^>]*>.*?</\1>", "", raw.decode("utf-8", "replace")))
                raise OSError(f"the page had no event listings, just {text[:80]!r} "
                              f"(status {r.status}, {len(raw)} bytes)")
            break
        except (OSError, http.client.HTTPException) as ex:
            if isinstance(ex, urllib.error.HTTPError) and ex.code != 429 and ex.code < 500:
                raise
            if wait is None:
                _down.add(host)
                raise
            print(f"  {host}: {ex}; trying again in {wait}s", file=sys.stderr)
            clock.sleep(wait)
    for enc in ("utf-8", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("utf-8", "replace")


def clean(s):
    """Strip tags, decode entities, tidy whitespace and stray odd characters."""
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = html.unescape(s).replace(" ", " ").replace("�", "'")
    return re.sub(r"\s+", " ", s).strip()


def guess_year(month, day):
    """Venue pages often omit the year: pick the one that puts the date nearest to today."""
    best = None
    for y in (TODAY.year - 1, TODAY.year, TODAY.year + 1):
        try:
            d = dt.date(y, month, day)
        except ValueError:
            continue
        if best is None or abs((d - TODAY).days) < abs((best - TODAY).days):
            best = d
    return best


MONTHS = {m: i for i, m in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}


def parse_time(s):
    """'7PM', '8:30pm', '7:00 pm', '19:00', '2-5pm', '6pm & 8:30pm' -> (time or None, display text)."""
    s = (s or "").strip().rstrip(":").strip()
    m = re.search(r"(\d{1,2})(?::(\d\d))?\s*([ap])\.?m", s, re.I)
    if m:
        h = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
        # "2-5pm": the am/pm belongs to the end of a range; start is pm too
        rng = re.match(r"\s*(\d{1,2})(?::(\d\d))?\s*-\s*\d", s)
        if rng:
            h = int(rng.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
            return dt.time(h, int(rng.group(2) or 0)), s.lower()
        return dt.time(h, int(m.group(2) or 0)), s.lower()
    m = re.fullmatch(r"(\d{1,2}):(\d\d)", s)
    if m:
        t = dt.time(int(m.group(1)), int(m.group(2)))
        return t, fmt_time(t)
    return None, s


def split_show_times(s):
    """'6pm & 8:30pm' -> ['6pm', '8:30pm'] (two shows). '6 & 8:30pm' -> ['6pm', '8:30pm'].
    A range such as '2-5pm' or a single time is returned as it is."""
    s = (s or "").strip().rstrip(":").strip()
    parts = [p for p in re.split(r"\s*(?:&|\band\b|,|/)\s*", s) if p]
    if len(parts) < 2 or not all(re.fullmatch(r"\d{1,2}(?::\d\d)?\s*([ap]\.?m\.?)?", p, re.I)
                                 for p in parts):
        return [s]
    last = re.search(r"[ap]\.?m\.?", parts[-1], re.I)
    return [p if re.search(r"[ap]\.?m", p, re.I) or not last else p + last.group() for p in parts]


def fmt_time(t):
    if t is None:
        return ""
    h = t.hour % 12 or 12
    return f"{h}{':%02d' % t.minute if t.minute else ''}{'am' if t.hour < 12 else 'pm'}"


def event(date, time, title, venue, *, timetext=None, detail="", url="", tags=(), tickets=""):
    return {
        "tickets": tickets,
        "date": date.isoformat(),
        "time": time.strftime("%H:%M") if time else "",
        "timetext": timetext if timetext is not None else fmt_time(time),
        "title": clean(title),
        "detail": clean(detail),
        "venue": venue,
        "url": url,
        "tags": sorted(set(tags)),
    }


# --------------------------------------------------------------------------------------
# Tagging: which events count as folk / trad, and which aren't music at all
# --------------------------------------------------------------------------------------
TRAD_WORDS = r"irish|scottish|celtic|session|trad|fiddl|old[- ]?tim|bluegrass|folk|ceili|ceilidh|" \
             r"contra|shanty|ballad|acoustic|americana|roots|string band|hoedown|cajun|honky|" \
             r"western swing|bal folk|klezmer|gypsy jazz|django|revels|morris|pub sing|windborne|" \
             r"shape[- ]note|sacred harp|mariachi|flamenco|o.donovan legacy|protest music|" \
             r"protest song|tuvan|throat sing|pizzica|talharpa|griot|kora\b|balafon|master musicians|" \
             r"\btraditional\b|bagpipe|uilleann|bodhr|concertina|banjo|mandolin|dobro|appalachian|" \
             r"gnawa|sevdah|sweetback sisters|\bfaun\b|pagan folk"
NONMUSIC_WORDS = r"trivia|comedy|karaoke|line danc|bingo|quiz|stand[- ]?up|spins\b|\bdj\b|" \
                 r"symposium|yearbook|lecture|commencement|storyslam|podcast|poetry|acrobat|\bcirque\b|circus"


# Stricter words for longer descriptions, which mention "acoustic", "session", "tradition"
# and so on for all sorts of music. Used where a listing has only a title and its own page
# has to be read (Arts at the Armory, Global Arts Live, Somerville Theatre & Crystal Ballroom).
DESC_WORDS = r"\bfolk\b|folk music|traditional music|traditional (?:folk|songs?|melod|repertoire)|" \
             r"celtic|irish|scottish|bluegrass|old[- ]time(?! (?:big band|jazz|swing))|fiddl|ballad|" \
             r"shanties|string band|griot|\bkora\b|gnawa|sevdah|roots music"


def folk_from_pages(events, page_text, workers=6):
    """For listings not already tagged folk, read each one's own page (once per URL) with
    page_text(url) and tag it folk if the description has one of DESC_WORDS."""
    from concurrent.futures import ThreadPoolExecutor
    todo = sorted({e["url"] for e in events if "folk" not in e["tags"] and e["url"]})

    def get(url):
        try:
            return url, clean(page_text(url)).lower()
        except Exception:
            return url, ""  # can't read it: judge by the title alone
    with ThreadPoolExecutor(max_workers=workers) as pool:
        found = {u for u, text in pool.map(get, todo) if re.search(DESC_WORDS, text)}
    for e in events:
        if e["url"] in found:
            e["tags"] = sorted(set(e["tags"]) | {"folk"})
    return events


def tag(e, extra=()):
    text = f"{e['title']} {e['detail']} {' '.join(extra)}".lower()
    tags = set(e["tags"]) | set(extra)
    if re.search(NONMUSIC_WORDS, text):
        tags.add("nonmusic")
    if re.search(TRAD_WORDS, text):
        tags.add("folk")
    if re.search(r"\bsession\b|\bjam\b", e["title"].lower()):
        tags.add("session")
    if re.search(r"\bweekly\b", text):
        tags.add("recurring")
    e["tags"] = sorted(tags)
    return e


# --------------------------------------------------------------------------------------
# Club Passim (Cambridge) - WordPress page; the first week is HTML, the rest is a JSON
# object ("remEvents") embedded in the page's "See More" script.
# --------------------------------------------------------------------------------------
PASSIM_URL = "https://www.passim.org/live-music/"
PASSIM_VENUES = {"a0T6A000000zOSEUA2": "Club Passim", "a0T6A0000014NdkUAE": "Passim Presents"}


def read_passim():
    s = fetch(PASSIM_URL)
    out = []
    # First block: rendered <li> cards
    ul = re.search(r'<ul class="events">(.*?)</ul>\s*<div class="load-more"', s, re.S)
    for li in re.findall(r"<li>(.*?)</li>(?=<li>|$)", ul.group(1) if ul else "", re.S):
        t = re.search(r'class="title[^"]*">(.*?)</a>', li, re.S)
        if not t:
            continue
        title_html = t.group(1)
        sub = re.search(r"<em>(.*?)</em>", title_html, re.S)
        title = clean(re.sub(r"<em>.*?</em>", "", title_html, flags=re.S))
        md = re.search(r'class="date"><em>\w+</em>\s*(\w{3})\w*\s+(\d+)', li)
        if not md:
            continue
        date = guess_year(MONTHS[md.group(1).lower()[:3]], int(md.group(2)))
        show = re.search(r"<em>Show</em>\s*([^<]+)", li)
        time, ttxt = parse_time(show.group(1) if show else "")
        url = re.search(r'href="([^"]+)"', li).group(1)
        cats = [clean(c) for c in re.findall(r'<li class="tag">(.*?)</li>', li)]
        cost = re.search(r'class="cost">([^<]*)', li)
        detail = " · ".join(x for x in [clean(sub.group(1)) if sub else "",
                                        clean(cost.group(1)) if cost else ""] if x)
        venue = "Club Passim"
        mt = re.search(r"\s+at\s+(.+)$", title)
        if mt and "passim" not in mt.group(1).lower():
            venue = f"Passim Presents @ {mt.group(1)}"
            title = title[:mt.start()]
        tix = re.search(r'href="([^"]+)"[^>]*class="tickets', li)
        out.append(tag(event(date, time, title, venue, timetext=ttxt, detail=detail, url=url,
                             tags=["folk"], tickets=tix.group(1) if tix else ""),
                       [c.lower() for c in cats]))
        if re.search(r"sold[\s_-]*out", li, re.I):
            out[-1]["soldout"] = True
    # Remaining events: JSON
    m = re.search(r"var remEvents\s*=\s*", s)
    if m:
        data, _ = json.JSONDecoder().raw_decode(s, m.end())
        for ev in data.values():
            try:
                d = dt.datetime.strptime(ev["date_and_time"], "%m/%d/%Y %I:%M %p")
            except (KeyError, ValueError):
                continue
            title = clean(ev.get("title"))
            venue = PASSIM_VENUES.get(ev.get("venue"), "Passim Presents")
            mt = re.search(r"\s+at\s+(.+)$", title)
            if venue != "Club Passim" and mt:
                venue = f"Passim Presents @ {mt.group(1)}"
                title = title[:mt.start()]
            cost = ev.get("cost")
            price = (f"${cost}{ev.get('cost_member') or ''}" if cost not in (None, "", 0) else "")
            if ev.get("sold_out"):
                price = ""  # shown as a "sold out" badge instead
            detail = " · ".join(x for x in [clean(ev.get("detail")), price] if x)
            cats = [c.lower() for c in (ev.get("cats") or {}).values()]
            tix = ev.get("purchase_url") or ""
            out.append(tag(event(d.date(), d.time(), title, venue, detail=detail,
                                 url=ev.get("permalink", ""), tags=["folk"],
                                 tickets=tix if tix.startswith("http") else ""), cats))
            if ev.get("sold_out"):
                out[-1]["soldout"] = True
    return out


# --------------------------------------------------------------------------------------
# The Burren (Davis Sq., Somerville) - hand-made HTML table: HEADER day, Room, Time, BAND, Text
# --------------------------------------------------------------------------------------
BURREN_URL = "https://www.burren.com/music.html"


def read_burren():
    s = fetch(BURREN_URL)
    out, date, room, cur, group = [], None, "", None, []
    # group: the listing(s) for the latest show; "6pm & 8:30pm" makes one listing per show time
    # a show with tickets has a "More Info" button linking to its ticket page, after its text
    for cls, body, tix in re.findall(
            r'class="(HEADER|Room|Time|BAND|Text)"\s*>(.*?)</(?:td|span)>|'
            r'href="(https?://tickets\.24hourmusic\.com/[^"]+)"', s, re.S):
        if tix:
            if group and cur is None and not group[0]["tickets"]:
                for g in group:
                    g["tickets"] = html.unescape(tix)
            continue
        txt = clean(body)
        if cls == "HEADER":
            m = re.match(r"\w+DAY\s+([A-Z]+)\s+(\d+)", txt, re.I)
            date = guess_year(MONTHS.get(m.group(1).lower()[:3], 0), int(m.group(2))) if m else None
        elif cls == "Room":
            room = txt.title().replace("The ", "")
        elif cls == "Time":
            cur = {"time": txt}
        elif cls == "BAND" and cur is not None and txt and date:
            group = []
            for part in split_show_times(cur["time"]):
                t, ttxt = parse_time(part)
                group.append(event(date, t, txt, f"Burren {room}".strip(), timetext=ttxt,
                                   url=BURREN_URL))
            out += group
            cur = None
        elif cls == "Text" and group and txt and not group[0]["detail"]:
            for g in group:
                g["detail"] = txt
    for e in out:
        # Burren titles are ALL CAPS; soften them, but keep a leading series name as-is
        e["title"] = re.sub(r"[A-ZÀ-ÖØ-Þ][A-ZÀ-ÖØ-Þ'&.\-]*(?:\s+[A-ZÀ-ÖØ-Þ][A-ZÀ-ÖØ-Þ'&.\-]*)*",
                            lambda m: smart_title(m.group()) if len(m.group()) > 3 else m.group(),
                            e["title"])
        tag(e)
    return out


def smart_title(s):
    small = {"and", "with", "the", "of", "a", "an", "&", "at", "in", "for", "to"}
    words = s.lower().split()
    res = []
    for i, w in enumerate(words):
        if i and w in small:
            res.append(w)
        elif w.startswith(("mc", "o'")) and len(w) > 2:
            res.append(w[:2].capitalize() + w[2:].capitalize())
        else:
            res.append(w[:1].upper() + w[1:])
    return " ".join(res)


# --------------------------------------------------------------------------------------
# McCarthy's & Toad (Porter Sq., Cambridge) - Elfsight event-calendar widget (JSON),
# with weekly / nth-weekday-of-month repeats that we expand ourselves.
# --------------------------------------------------------------------------------------
MCC_PAGE = "https://www.mccarthystoad.com/calendar"
MCC_WIDGET = "3fdd143a-e20d-4e92-9fcb-84d101240a59"
MCC_FEED = ("https://core.service.elfsight.com/p/boot/?page="
            "https%3A%2F%2Fwww.mccarthystoad.com%2Fcalendar&w=" + MCC_WIDGET)
WEEKDAYS = {"mo": 0, "tu": 1, "we": 2, "th": 3, "fr": 4, "sa": 5, "su": 6}


def read_mccarthys(days):
    data = json.loads(fetch(MCC_FEED))
    widget = data["data"]["widgets"][MCC_WIDGET]["data"]["settings"]
    locs = {l["id"]: l["name"] for l in widget.get("locations", [])}
    types = {t["id"]: t["name"] for t in widget.get("eventTypes", [])}
    end = TODAY + dt.timedelta(days=days)
    out = []
    for ev in widget["events"]:
        start = dt.date.fromisoformat(ev["start"]["date"])
        t = dt.time.fromisoformat(ev["start"]["time"]) if ev["start"].get("time") else None
        # occurrence dates
        rp = ev.get("repeatPeriod", "noRepeat")
        until = end
        if ev.get("repeatEnds") == "onDate" and ev.get("repeatEndsDate"):
            try:
                until = min(end, dt.date.fromisoformat(str(ev["repeatEndsDate"])[:10]))
            except ValueError:
                pass
        dates = []
        if rp == "noRepeat":
            dates = [start]
        elif rp == "weeklyOn":
            wds = {WEEKDAYS[d] for d in ev.get("repeatWeeklyOnDays") or []} or {start.weekday()}
            step = max(1, int(ev.get("repeatInterval") or 1))
            d = max(start, TODAY - dt.timedelta(days=7))
            while d <= until:
                if d.weekday() in wds and ((d - start).days // 7) % step == 0:
                    dates.append(d)
                d += dt.timedelta(days=1)
        elif rp == "nthDayInMonth":
            n = (start.day - 1) // 7  # 0 = first, 3 = fourth
            d = max(start, TODAY.replace(day=1))
            while d <= until:
                if d.weekday() == start.weekday() and (d.day - 1) // 7 == n:
                    dates.append(d)
                d += dt.timedelta(days=1)
        elif rp in ("daily",):
            d = max(start, TODAY)
            while d <= until:
                dates.append(d)
                d += dt.timedelta(days=1)
        else:
            dates = [start]
        # exceptions (skip / reschedule); their dates are epoch ms, sometimes UTC-midnight
        exc = {}
        for x in ev.get("exceptions") or []:
            ts = x.get("originalDate")
            if ts is None:
                continue
            u = dt.datetime.fromtimestamp(ts / 1000, dt.timezone.utc)
            for d in {u.date(), (u.astimezone(TZ) if TZ else u - dt.timedelta(hours=5)).date()}:
                exc[d] = x
        occ = []
        for d in dates:
            x = exc.get(d)
            if x and x.get("type") == "skip":
                continue
            if x and x.get("type") == "reschedule" and x.get("rescheduledStart"):
                rs = x["rescheduledStart"]
                occ.append((dt.date.fromisoformat(rs["date"]),
                            dt.time.fromisoformat(rs["time"]) if rs.get("time") else t))
            else:
                occ.append((d, t))
        loc = next((locs[i] for i in ev.get("location") or [] if i in locs), "")
        typ = next((types[i] for i in ev.get("eventType") or [] if i in types), "")
        if loc.startswith("Upstairs") or typ.startswith("Upstairs"):
            venue = "Upstairs @ McCarthy's"
        elif loc == "Toad" or typ == "Toad Stage":
            venue = "Toad"
        else:
            venue = "McCarthy's (session table)" if "session" in (loc + typ).lower() else "McCarthy's"
        desc = clean(ev.get("description"))
        # McCarthy's adds a "More Info / Buy Tickets" button (a 24 Hour Music ticket page) to
        # ticketed shows, mostly upstairs concerts
        tix = next((a["link"].get("value", "") for a in ev.get("actions") or []
                    if a.get("type") == "link" and isinstance(a.get("link"), dict)
                    and ("ticket" in (a.get("text") or "").lower()
                         or "tickets." in a["link"].get("value", ""))), "")
        if len(desc) > 160:
            desc = desc[:157].rsplit(" ", 1)[0] + "…"
        for d, tt in occ:
            extra = ["session"] if "session" in typ.lower() else []
            if rp != "noRepeat":
                extra.append("recurring")
            if rp == "nthDayInMonth":
                extra.append("monthly")
            out.append(tag(event(d, tt, ev["name"], venue, detail=desc, url=MCC_PAGE,
                                 tickets=tix if tix.startswith("http") else ""), extra))
    return out


# --------------------------------------------------------------------------------------
# BCMFest, Passim's Boston Celtic Music Festival (January). The festival page ends with
# "Ticket Links": uniform cards (title, description, day, date, show time, price).
# The URL below always redirects to the current year's festival page.
# --------------------------------------------------------------------------------------
BCMFEST_URL = "https://www.passim.org/bcmfest/"
BCMFEST_VENUES = ["Club Passim", "Arts at the Armory", "Somerville Theatre", "Crystal Ballroom",
                  "The Rockwell", "Sanders Theatre"]


def read_bcmfest():
    s = fetch(BCMFEST_URL)
    start = s.find("Ticket Links")
    ul = re.search(r'<ul class="events">(.*?)</ul>', s[start:], re.S) if start >= 0 else None
    out = []
    for li in re.findall(r"<li>(.*?)</li>", ul.group(1) if ul else "", re.S):
        t = re.search(r'class="title">(.*?)(?:<em>(.*?)</em>)?</a>', li, re.S)
        md = re.search(r'class="date"><span class="day">\w+</span>\s*(\w{3})\w*\s+(\d+)', li)
        if not (t and md):
            continue
        title, desc = clean(t.group(1)), clean(t.group(2))
        if "pass" in title.lower():  # "Festival Pass" is a ticket, not a concert
            continue
        date = guess_year(MONTHS[md.group(1).lower()[:3]], int(md.group(2)))
        tm = re.search(r'class="time"><span class="label">\w+</span>\s*([^<]+)', li)
        time, ttxt = parse_time(tm.group(1) if tm else "")
        # venue: "Arts at the Armory - Gnoss", "Nightcap at Somerville Theatre", or the blurb
        venue = next((v for v in BCMFEST_VENUES if v.lower() in title.lower()), "")
        if venue:
            title = re.sub(rf"\s*(-\s*)?(at\s+)?{re.escape(venue)}\s*(-\s*)?", " ", title,
                           flags=re.I).strip()
        else:
            venue = next((v for v in BCMFEST_VENUES if v.lower() in desc.lower()), "")
        if not venue:  # the lineup text higher on the page says "<Name> Thur. Jan 14 at <Venue>, 7:30pm"
            m = re.search(re.escape(title) + r"\W+(?:\w+\.?\s+)?\w{3}\w*\.?\s+\d{1,2}\s+at\s+([^;,\d]+)",
                          clean(s[:start]))
            venue = m.group(1).strip() if m else "various venues"
        price = re.search(r'class="tickets"[^>]*>([^<]+)', li)
        detail = " · ".join(x for x in [desc, clean(price.group(1)) if price else ""] if x)
        link = re.search(r'href="(https?://[^"]+)"', li)
        out.append(tag(event(date, time, f"BCMFest: {title}", venue, timetext=ttxt,
                             detail=detail, url=link.group(1) if link else BCMFEST_URL,
                             tags=["folk"])))
    return out


# --------------------------------------------------------------------------------------
# Global Arts Live (Boston and Cambridge) - Drupal; the home page lists the season,
# with an ISO date-time on each event.
# --------------------------------------------------------------------------------------
GAL_URL = "https://www.globalartslive.org/"


def read_gal():
    s = fetch(GAL_URL)
    out = []
    for row in re.findall(r'<li class="views-row[^"]*">(.*?)</li>', s, re.S):
        t = re.search(r'views-field-title.*?<a class="event-links" href="([^"]+)">(.*?)</a>', row, re.S)
        when = re.search(r'content="(\d{4}-\d\d-\d\dT\d\d:\d\d)', row)
        if not (t and when):
            continue
        d = dt.datetime.fromisoformat(when.group(1))
        stage = re.search(r'href="/venue/[^"]*">(.*?)</a>', row)
        body = re.search(r'views-field-body.*?field-content">(.*?)<a ', row, re.S)
        title = clean(t.group(2))
        if title.isupper():
            title = smart_title(title)
        venue = f"Global Arts Live @ {clean(stage.group(1))}" if stage else "Global Arts Live"
        tix = re.search(r'href="(https?://my\.globalartslive\.org/[^"]+)"', row)
        out.append(tag(event(d.date(), d.time(), title, venue,
                             detail=clean(body.group(1)) if body else "",
                             url=GAL_URL.rstrip("/") + t.group(1),
                             tickets=tix.group(1) if tix else "")))
    # the home page gives a title and a line or two; the show's own page says more
    return folk_from_pages(out, lambda u: (re.search(
        r'(?s)views-field-body.*?field-content">(.*?)</div>\s*</div>', fetch(u)) or [""])[0])


# --------------------------------------------------------------------------------------
# Arts at the Armory (Somerville) - a busy arts center (markets, comedy, film...).
# Its calendar feed (.ics) is read, and only music events that look folky are kept:
# anything matching ARMORY_PICKS, or the general folk words in the title or description.
# --------------------------------------------------------------------------------------
ARMORY_PAGE = "https://artsatthearmory.org/upcoming-events/"
ARMORY_ICS = "https://artsatthearmory.org/events.ics"
ARMORY_PICKS = r"pub sing|windborne|shape[- ]note|sacred harp|shanty|ukulele|honky ?tonk|" \
               r"bcmfest|gnoss|ceili|contra|sing-?along|song circle"


def ics_events(text):
    """Minimal .ics reader: yields dicts of the fields of each VEVENT."""
    text = re.sub(r"\r?\n[ \t]", "", text)  # unfold continuation lines
    for block in text.split("BEGIN:VEVENT")[1:]:
        ev = {}
        for line in block.split("END:VEVENT")[0].splitlines():
            key, _, val = line.partition(":")
            if not val:
                continue
            name = key.split(";")[0]
            val = re.sub(r"\\([,;\\])", r"\1", val).replace("\\n", "\n").replace("\\N", "\n")
            ev[name] = val
        yield ev


def read_armory():
    out = []
    for ev in ics_events(fetch(ARMORY_ICS)):
        cats = ev.get("CATEGORIES", "").lower()
        title = clean(ev.get("SUMMARY"))
        desc = clean(ev.get("DESCRIPTION"))
        pick = re.search(ARMORY_PICKS, title.lower())
        folky = re.search(TRAD_WORDS, title.lower()) or re.search(DESC_WORDS, desc.lower())
        if not (pick or ("music" in cats and folky)):
            continue
        m = re.match(r"(\d{8})(?:T(\d{4}))?", ev.get("DTSTART", ""))
        if not m:
            continue
        d = dt.datetime.strptime(m.group(1), "%Y%m%d").date()
        t = dt.datetime.strptime(m.group(2), "%H%M").time() if m.group(2) else None
        if len(desc) > 160:
            desc = desc[:157].rsplit(" ", 1)[0] + "…"
        out.append(tag(event(d, t, title, "Arts at the Armory", detail=desc,
                             url=ev.get("URL", ARMORY_PAGE), tags=["folk"])))
    return out


# --------------------------------------------------------------------------------------
# Revels (Cambridge) - Midwinter Revels at Sanders, pub sings, chantey sings, RiverSing...
# The events page loads its list from a WordPress ajax call that returns HTML cards with a
# date ("12.11.2026" or a range "12.11.2026 - 12.28.2026"), title and link. Event pages have
# no structured time or venue, so the venue is guessed from known hall names in the page.
# merge_revels() then folds Revels events into other sources' listings of the same event.
# --------------------------------------------------------------------------------------
REVELS_PAGE = "https://revels.org/shows-events/"
REVELS_AJAX = "https://revels.org/wp-admin/admin-ajax.php"
REVELS_VENUES = ["Sanders Theatre", "The Burren", "Arts at the Armory", "Club Passim",
                 "Somerville Theatre", "Crystal Ballroom", "Harvard Square",
                 "First Parish", "Old South", "Charles River", "Watertown", "Lexington"]


def read_revels():
    out = []
    for page in range(1, 6):
        body = urllib.parse.urlencode({"action": "get_filtered_events", "date_filter": "upcoming",
                                       "category": "", "search": "", "page": page}).encode()
        data = json.loads(fetch(REVELS_AJAX, body))["data"]
        for card in re.findall(r'<div class="cell[^"]*event-card(.*?)Explore</a>', data["html"], re.S):
            dates = re.findall(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", re.sub(r"<!--.*?-->", "", card, flags=re.S))
            title = re.search(r'class="h4[^"]*">(.*?)</div>', card, re.S)
            link = re.search(r'href="([^"]+)"', card)
            if not (dates and title) or re.search(r"cancel", title.group(1), re.I):
                continue
            first, last = [dt.date(int(y), int(m), int(d)) for m, d, y in (dates[0], dates[-1])]
            url = link.group(1) if link else REVELS_PAGE
            venue = "Revels"
            try:  # one small fetch per upcoming event, to find where it is
                txt = clean(fetch(url))
                found = [v for v in REVELS_VENUES if v.lower() in txt.lower()]
                if found:
                    venue = f"Revels @ {found[0]}"
            except Exception:
                pass
            e = event(max(first, TODAY), None, clean(title.group(1)), venue, url=url,
                      detail=(f"{first:%b} {first.day} – {last:%b} {last.day}; see the Revels site for "
                              f"dates and times" if last > first else ""), tags=["folk"])
            e["last"] = last.isoformat()
            out.append(tag(e))
        if data.get("page", 1) >= data.get("total_pages", 1):
            break
    return out


def merge_revels(events):
    """Fold Revels listings into another source's listing of the same event (e.g. a chantey
    sing in the Burren's calendar, which has the time): that listing then belongs to both
    sources, and shows if either checkbox is on."""
    stop = {"revels", "the", "and", "with", "of", "a", "an", "at", "in", "series", "legacy",
            "brian", "o'donovan", "presents", "inc", "inc."}
    words = lambda s: {w for w in re.findall(r"[a-z']+", s.lower()) if w not in stop and len(w) > 2}
    revels = [e for e in events if e["src"] == "revels"]
    others = [e for e in events if e["src"] != "revels"]
    keep = []
    for rv in revels:
        rw = words(rv["title"])
        last = rv.pop("last", rv["date"])
        need = max(1, -(-len(rw) * 3 // 5))  # most (60%) of the distinctive words must match
        hits = [o for o in others if rv["date"] <= o["date"] <= last and rw
                and len(rw & words(o["title"])) >= need]
        if hits:
            for o in hits:
                if "revels" not in o["src"].split():
                    o["src"] += " revels"
        else:
            keep.append(rv)
    return others + keep


# --------------------------------------------------------------------------------------
# The Druid (Inman Sq., Cambridge) - its site is a JavaScript app (Base44) whose music page
# lists no individual events, only its weekly music hours, in one line such as
#   "Monday, Wednesday & Thursday 8pm onwards · Saturday 4pm onwards · Sunday 12pm onwards."
# That line is found in the site's script and turned into weekly listings.
# --------------------------------------------------------------------------------------
DRUID_PAGE = "https://druidpub.com/music"
DAY_NAMES = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def read_druid(days):
    page = fetch(DRUID_PAGE)
    js = re.search(r'src="(/assets/index-[^"]+\.js)"', page)
    if not js:
        raise ValueError("couldn't find the site's script")
    code = fetch("https://druidpub.com" + js.group(1))
    line = next((s for s in re.findall(r'children:"([^"]*onwards[^"]*)"', code)
                 if any(d in s.lower() for d in DAY_NAMES)), None)
    if not line:
        raise ValueError("couldn't find the music hours line")
    hours = {}  # weekday -> (time, text)
    for part in re.split(r"\s*[·•|]\s*", line.strip(" .")):
        t, _ = parse_time(part)
        wds = [i for i, d in enumerate(DAY_NAMES) if d in part.lower()]
        for wd in wds:
            hours[wd] = (t, f"{fmt_time(t)} on" if t else "")
    if not hours:
        raise ValueError(f"couldn't read the music hours: {line!r}")
    out = []
    for i in range(days + 1):
        d = TODAY + dt.timedelta(days=i)
        if d.weekday() in hours:
            t, ttxt = hours[d.weekday()]
            out.append(tag(event(d, t, "Live music", "The Druid", timetext=ttxt,
                                 detail="The pub posts its weekly music hours, not who's playing.",
                                 url=DRUID_PAGE, tags=["folk", "recurring"])))
    return out


# --------------------------------------------------------------------------------------
# Page output
# --------------------------------------------------------------------------------------
# --------------------------------------------------------------------------------------
# St. Brigid's Well (Magoun Sq., Somerville) - posts its sessions only on Instagram, which
# can't be read automatically, so they are written out here. When the pub changes them, edit
# this table and BRIGID_AS_OF. From its Dec. 4, 2026 post, instagram.com/p/DgiwKtPvCWi/
# --------------------------------------------------------------------------------------
BRIGID_PAGE = "https://www.instagram.com/saintbrigidswell/"
BRIGID_AS_OF = "December 2026"
BRIGID_SESSIONS = {  # weekday (0 = Monday) -> start time
    1: dt.time(19, 0),   # Tuesday 7pm
    5: dt.time(13, 30),  # Saturday 1:30pm
    6: dt.time(13, 30),  # Sunday 1:30pm
}


def read_brigid(days):
    out = []
    for i in range(days + 1):
        d = TODAY + dt.timedelta(days=i)
        if d.weekday() in BRIGID_SESSIONS:
            out.append(tag(event(d, BRIGID_SESSIONS[d.weekday()], "Irish Session", "St. Brigid's Well",
                                 detail=f"Weekly times as the pub posted them in {BRIGID_AS_OF}; "
                                        f"check its Instagram for changes.",
                                 url=BRIGID_PAGE, tags=["folk", "recurring"])))
    return out


# --------------------------------------------------------------------------------------
# Somerville Theatre and its Crystal Ballroom (Davis Sq.) - two WordPress sites from the
# same owner, each with an events page listing title, date, time and a Ticketmaster link.
# Most shows are rock, comedy, film and the like, and titles alone rarely say what kind of
# music it is, so each show's own page is read for folk words (DESC_WORDS).
# --------------------------------------------------------------------------------------
STHEATRE_URL = "https://www.somervilletheatre.com/events/"
CRYSTAL_URL = "https://www.crystalballroomboston.com/events/"


def davis_title(title):
    """'Vivo Performing Arts presents: Damir Imamović' -> ('Damir Imamović', 'Vivo Performing Arts')"""
    title = re.sub(r"\s*\*[^*]*\*\s*", " ", title).strip()  # "*NEW DATE*"
    m = re.match(r"(.+?)\s+presents?:?\s+(.+)", title, re.I)
    if m and len(m.group(1).split()) <= 5:
        title, who = m.group(2), m.group(1)
    else:
        who = ""
    if title.isupper():
        title = smart_title(title)
    return title, who


def davis_page_text(url):
    s = re.sub(r"(?s)<(script|style|noscript)[^>]*>.*?</\1>", "", fetch(url))
    m = re.search(r'(?s)class="entry-content"(.*?)(?:Now Playing|class="gform|</article>)', s)
    return clean(m.group(1) if m else "")


def read_davis():
    out = []
    st = fetch(STHEATRE_URL, expect='<div class="wp_theatre_event">')
    for blk in st.split('<div class="wp_theatre_event">')[1:]:
        t = re.search(r'event_title">(.*?)</div>', blk, re.S)
        d = re.search(r'event_startdate">(.*?)</div>', blk)
        if not (t and d):
            continue
        try:
            date = dt.datetime.strptime(clean(d.group(1)), "%B %d, %Y").date()
        except ValueError:
            continue
        tm = re.search(r'event_starttime">(.*?)</div>', blk)
        time, _ = parse_time(clean(tm.group(1)) if tm else "")
        title, who = davis_title(clean(t.group(1)))
        link = re.search(r'href="(https?://[^"]+/production/[^"]+)"', blk)
        tix = re.search(r'href="(https?://[^"]+)"[^>]*wp_theatre_event_tickets_url', blk)
        out.append(event(date, time, title, "Somerville Theatre",
                         detail=f"Presented by {who}" if who else "",
                         url=link.group(1) if link else STHEATRE_URL,
                         tickets=tix.group(1) if tix else ""))
    cb = fetch(CRYSTAL_URL, expect='<article id="event-')
    for art in re.findall(r'<article id="event-(.*?)</article>', cb, re.S):
        t = re.search(r'<h2 class="entry-title"><a href="([^"]+)"[^>]*>(.*?)</a>', art, re.S)
        d = re.search(r'fa-calendar[^>]*></i>\s*\w+,\s*(\w+ \d+, \d{4})', art)
        if not (t and d):
            continue
        try:
            date = dt.datetime.strptime(d.group(1), "%b %d, %Y").date()
        except ValueError:
            continue
        tm = re.search(r"Show\s+(\d[^<]*?(?:am|pm))", art, re.I)
        time, _ = parse_time(tm.group(1) if tm else "")
        title, who = davis_title(clean(t.group(2)))
        tix = re.search(r'href="(https?://[^"]+)"[^>]*>\s*Purchase Tickets', art)
        out.append(event(date, time, title, "Crystal Ballroom",
                         detail=f"Presented by {who}" if who else "", url=t.group(1),
                         tickets=tix.group(1) if tix else ""))
    out = [tag(e) for e in out if not re.search(r"\bpass\b", e["title"], re.I)]  # festival passes
    return folk_from_pages(out, davis_page_text)


def merge_davis(events):
    """Somerville Theatre and the Crystal Ballroom also host BCMFest and Global Arts Live shows,
    which those sources list already, often with more detail. Fold such a listing into the
    other source's listing on the same date when their names share a distinctive word; that
    listing then belongs to both sources and shows if either checkbox is on."""
    stop = {"the", "and", "with", "of", "a", "an", "at", "in", "band", "presents", "global", "arts",
            "live", "bcm", "bcmfest", "boston", "celtic", "music", "festival", "evening", "night",
            "vivo", "performing", "trio", "quartet", "series", "legacy", "brian", "o'donovan"}
    words = lambda s: {w for w in re.findall(r"[a-zà-ÿ']+", s.lower()) if w not in stop and len(w) > 3}
    mine = [e for e in events if e["src"] == "somervilletheatrecrystalballroom"]
    others = [e for e in events if e["src"] != "somervilletheatrecrystalballroom"]
    keep = []
    for m in mine:
        hits = [o for o in others if o["date"] == m["date"] and words(m["title"]) & words(o["title"])]
        for o in hits:
            if m["src"] not in o["src"].split():
                o["src"] += " " + m["src"]
            if "folk" in m["tags"]:  # e.g. Global Arts Live's title said nothing folky, ours did
                o["tags"] = sorted(set(o["tags"]) | {"folk"})
            if o["venue"] in ("Global Arts Live", "Passim Presents"):  # no hall named
                o["venue"] = f'{o["venue"]} @ {m["venue"]}'
        if not hits:
            keep.append(m)
    return others + keep

# --------------------------------------------------------------------------------------
# Map: where each listing is. Venue names are matched in order (first match wins), so put
# the more specific ones first. Coordinates are from OpenStreetMap for each street address.
# A listing whose venue matches none of these is left off the map, and the map says so.
# --------------------------------------------------------------------------------------
PLACES = [
    (r"crystal ballroom|somerville theat", "Somerville Theatre & Crystal Ballroom", 42.39665, -71.12303),
    (r"the platform|takeda theat|tempo stage", "The Platform (Global Arts Live)", 42.36368, -71.08270),
    (r"arrow street", "Arrow Street Arts", 42.37079, -71.11459),
    (r"rockwell", "The Rockwell", 42.39557, -71.12186),
    (r"cutler majestic", "Emerson Cutler Majestic Theatre", 42.35155, -71.06512),
    (r"sanders", "Sanders Theatre", 42.37601, -71.11512),
    (r"armory", "Arts at the Armory", 42.38966, -71.10600),
    (r"burren", "The Burren", 42.39539, -71.12174),
    (r"mccarthy|\btoad\b", "McCarthy's & Toad", 42.38897, -71.12001),
    (r"brigid", "St. Brigid's Well", 42.39696, -71.10389),
    (r"druid", "The Druid", 42.37376, -71.10016),
    (r"club passim", "Club Passim", 42.37429, -71.12002),
]


def place_of(venue):
    return next((i for i, (pat, *_rest) in enumerate(PLACES) if re.search(pat, venue, re.I)), None)


# Sources that keep their checkbox even with nothing listed: Revels is seasonal, with events
# in parks and other places through the year.
ALWAYS_SHOWN = {"revels"}
SEASONAL = {"revels", "bcmfest"}  # may really have no events; for the others, none is an error

REPEAT_DAYS = 60  # how far ahead to fill in repeating events (see main)

SOURCES = [
    ("Club Passim", PASSIM_URL, lambda days: read_passim()),
    ("BCMFest", BCMFEST_URL, lambda days: read_bcmfest()),
    ("The Burren", BURREN_URL, lambda days: read_burren()),
    ("McCarthy's & Toad", MCC_PAGE, read_mccarthys),
    ("The Druid", DRUID_PAGE, read_druid),
    ("St. Brigid's Well", BRIGID_PAGE, read_brigid),
    ("Arts at the Armory", ARMORY_PAGE, lambda days: read_armory()),
    ("Somerville Theatre & Crystal Ballroom", STHEATRE_URL, lambda days: read_davis()),
    ("Global Arts Live", GAL_URL, lambda days: read_gal()),
    ("Revels", REVELS_PAGE, lambda days: read_revels()),
]

CSS = """
body{font:16px/1.45 Georgia,'Times New Roman',serif;max-width:52rem;margin:0 auto;padding:1rem 1.25rem 3rem;
     color:#222;background:#fdfbf6}
h1{font-size:1.7rem;margin:.5rem 0 .2rem;color:#5a2a0c}
.sub{color:#666;margin:0 0 1rem;font-size:.95rem}
.controls{position:sticky;top:0;background:#fdfbf6;padding:.5rem 0;border-bottom:1px solid #ddd;
          font:14px/1.6 system-ui,sans-serif;display:flex;flex-wrap:wrap;gap:.25rem 1rem;z-index:1}
.controls label{white-space:nowrap;cursor:pointer}
.controls button{font:12px system-ui,sans-serif;padding:1px 8px;border:1px solid #c9b79a;border-radius:4px;
                 background:#fff;color:#5a2a0c;cursor:pointer}
.controls button:hover{background:#f6efe2}
h2{font-size:1.1rem;margin:1.4rem 0 .3rem;color:#5a2a0c;border-bottom:1px solid #e3d9c6}
ul{list-style:none;margin:0;padding:0}
li{margin:.2rem 0 .45rem;padding-left:1.1rem;text-indent:-1.1rem}
li::before{content:"\\2022";color:#a0522d;display:inline-block;width:1.1rem;text-indent:0}
.title{font-weight:bold;color:#222;text-decoration:none}
a.title{text-decoration:underline;text-decoration-color:#a0522d;text-underline-offset:2px}
a.title:hover{color:#a0522d}
.venue{color:#5a2a0c}
.time{color:#555}
a.tix{font:12px system-ui,sans-serif;color:#fff;background:#a0522d;padding:0 6px;border-radius:3px;
      text-decoration:none;white-space:nowrap;vertical-align:1px}
a.tix:hover{background:#5a2a0c}
.soldout{font:12px system-ui,sans-serif;color:#fff;background:#777;padding:0 6px;border-radius:3px;
         text-decoration:none;white-space:nowrap;vertical-align:1px;text-transform:uppercase;letter-spacing:.03em}
a.soldout:hover{background:#555}
button.cal{font:12px system-ui,sans-serif;color:#5a2a0c;background:#fff;border:1px solid #c9b79a;
           border-radius:3px;padding:0 6px;cursor:pointer;vertical-align:1px;text-indent:0}
button.cal:hover{background:#f6efe2}
#calmenu{position:absolute;z-index:5;background:#fff;border:1px solid #c9b79a;border-radius:6px;
         box-shadow:0 3px 12px rgba(0,0,0,.15);padding:.3rem 0;font:14px system-ui,sans-serif;min-width:13rem}
#calmenu a{display:block;padding:.3rem .9rem;color:#222;text-decoration:none;text-indent:0}
#calmenu a:hover{background:#f6efe2}
#calmenu .note{padding:.3rem .9rem 0;color:#888;font-size:11px;border-top:1px solid #eee;margin-top:.2rem}
.detail{display:block;color:#666;font-size:.88rem;text-indent:0}
.hidden{display:none}
footer{margin-top:2rem;color:#777;font-size:.85rem;font-family:system-ui,sans-serif}
footer .err{color:#a00}
footer .repo{margin-top:1rem;padding-top:.6rem;border-top:1px solid #e3d9c6;font-size:.9rem}
#mapline{margin:.8rem 0 .3rem}
#mapbtn{font:1.02rem system-ui,sans-serif;padding:8px 20px;border:2px solid #a0522d;border-radius:6px;
        color:#a0522d;background:#fff;cursor:pointer}
#mapbtn:hover{background:#f6efe2}
#map{height:24rem;margin:.4rem 0 .2rem;border:1px solid #c9b79a;border-radius:8px;background:#f6efe2}
.mapnote{font:12px system-ui,sans-serif;color:#888;margin:0 0 .5rem}
.leaflet-popup-content{font:13px/1.4 system-ui,sans-serif;max-height:18rem;overflow-y:auto}
.leaflet-popup-content .ev{display:block;margin:.35rem 0 0}
.weekly{margin:1rem 0 .5rem;padding:.4rem .8rem;background:#f6efe2;border:1px solid #e3d9c6;border-radius:6px}
.weekly summary{cursor:pointer;font-weight:bold;color:#5a2a0c}
.weekly .note{color:#666;font-size:.88rem;margin:.4rem 0}
.weekly h3{font-size:1rem;margin:.7rem 0 .2rem;color:#5a2a0c}
"""

JS = """
// The page is built once a day, early in the morning, and GitHub sometimes runs that late or
// skips it. So the browser works out today's date in Boston itself: earlier days are hidden
// and "today" goes on the right day, whenever the page was built.
const todayISO=new Intl.DateTimeFormat('en-CA',{timeZone:'America/New_York'}).format(new Date());
document.querySelectorAll('section[data-date]').forEach(s=>{
  s.querySelectorAll('.today').forEach(x=>x.remove());
  if(s.dataset.date<todayISO) s.classList.add('past');
  else if(s.dataset.date===todayISO) s.querySelector('h2').insertAdjacentHTML('beforeend','<span class="today"> — today</span>');
});
const boxes=[...document.querySelectorAll('.controls input')];
function apply(){
  const on=Object.fromEntries(boxes.map(b=>[b.value,b.checked]));
  document.querySelectorAll('li[data-venue]').forEach(li=>{
    const t=li.dataset.tags.split(' ');
    let show=li.dataset.src.split(' ').some(s=>on['v:'+s]);  // shown if any of its sources is on
    if(!on['opt:recurring'] && t.includes('recurring') && !li.closest('.weekly')) show=false;
    li.classList.toggle('hidden',!show);
  });
  document.querySelectorAll('.weekly .wd').forEach(d=>
    d.classList.toggle('hidden',!d.querySelector('li:not(.hidden)')));
  document.querySelectorAll('section').forEach(s=>
    s.classList.toggle('hidden',s.classList.contains('past')||!s.querySelector('li:not(.hidden)')));
  const none=document.getElementById('none');
  if(none) none.classList.toggle('hidden',!!document.querySelector('section:not(.hidden)'));
  localStorage.setItem('folkcal',JSON.stringify(on));
  if(window.drawMap) drawMap(true);
}
try{const s=JSON.parse(localStorage.getItem('folkcal')||'{}');boxes.forEach(b=>{if(b.value in s)b.checked=s[b.value]})}catch(e){}
boxes.forEach(b=>b.addEventListener('change',apply));
document.querySelectorAll('.controls button[data-venues]').forEach(btn=>btn.addEventListener('click',()=>{
  boxes.filter(b=>b.value.startsWith('v:')).forEach(b=>b.checked=btn.dataset.venues==='on');
  apply();
}));
apply();
"""


# "+ calendar" menu: links that open a new-event form in Google, Outlook.com, Microsoft 365 and
# Yahoo, plus a one-event .ics file made in the browser (Apple Calendar and anything else).
# Nothing extra is stored on the site. A raw string, so JavaScript's backslashes survive.
MAP_JS = r"""
// Map (Leaflet, kept with the page; tiles from OpenStreetMap), loaded only on "Show map".
// One dot per venue, sized by how many of its listings are showing.
let map=null,dots=[];
function vis(k){return [...document.querySelectorAll('section:not(.hidden) li[data-p="'+k+'"]:not(.hidden)')]}
function h(s){const d=document.createElement('div');d.textContent=s;return d.innerHTML}
function popup(k){
  const g=new Map();
  vis(k).forEach(li=>{const key=li.querySelector('.title').textContent;
    if(!g.has(key))g.set(key,[]);g.get(key).push(li)});
  let s='<b>'+h(P[k].name)+'</b>',n=0;
  for(let [key,lis] of g){
    if(++n>25){s+='<span class="ev"><i>and '+(g.size-25)+' more…</i></span>';break}
    const seen=new Set();lis=lis.filter(li=>!seen.has(li.dataset.d)&&seen.add(li.dataset.d));  // two shows a day: once
    const shown=lis.slice(0,6).map(li=>'<a href="#'+li.id+'">'+h(li.dataset.d)+'</a>').join(', ');
    s+='<span class="ev">'+h(key)+'<br>'+shown+(lis.length>6?', … ('+lis.length+' dates)':'')+'</span>';
  }
  return s}
window.drawMap=function(fit){if(!map)return;const pts=[];
  dots.forEach((m,k)=>{const c=vis(k).length;
    if(c){m.setRadius(5+3*Math.sqrt(c));m.addTo(map);pts.push(m.getLatLng())}else m.remove()});
  if(fit&&pts.length)map.fitBounds(L.latLngBounds(pts),{padding:[25,25],maxZoom:15})};
function initMap(){map=L.map('map');
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,
    attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'}).addTo(map);
  dots=P.map((p,k)=>L.circleMarker([p.lat,p.lon],{color:'#5a2a0c',weight:1.5,fillColor:'#a0522d',
    fillOpacity:.55}).bindTooltip(h(p.name)).bindPopup(()=>popup(k)));
  drawMap(true)}
function toggleMap(){const box=document.getElementById('mapbox'),b=document.getElementById('mapbtn');
  const show=box.classList.contains('hidden');box.classList.toggle('hidden',!show);
  b.textContent=show?'Hide map':'Show map';
  if(!show)return;if(map){map.invalidateSize();drawMap(true);return}
  const css=document.createElement('link');css.rel='stylesheet';css.href='leaflet/leaflet.css';
  document.head.appendChild(css);
  const js=document.createElement('script');js.src='leaflet/leaflet.js';js.onload=initMap;
  js.onerror=()=>{document.getElementById('map').textContent='Sorry, the map could not be loaded.'};
  document.head.appendChild(js)}
const mb=document.getElementById('mapbtn');if(mb)mb.addEventListener('click',toggleMap);
"""

CAL_JS = r"""
const CAL_NOTE='From the Folk & Trad Concert Report, https://erich666.github.io/folkstuff/ - check the venue for exact times.';
function calInfo(btn){
  const li=btn.closest('li'), a=li.querySelector('.title'), det=li.querySelector('.detail');
  return {title:a.textContent.trim(), venue:li.querySelector('.venue').textContent.trim(),
          url:a.href||'', detail:det?det.textContent.trim():'',
          ds:btn.dataset.ds, de:btn.dataset.de, allDay:btn.dataset.ds.length===10};
}
const compact=s=>s.replace(/[-:]/g,'');
const local=iso=>compact(iso.slice(0,19));                      // 20261204T193000
const utc=iso=>new Date(iso).toISOString().replace(/[-:]/g,'').replace(/\.\d{3}/,'');  // ...Z
const calBody=i=>[i.detail,i.url,CAL_NOTE].filter(Boolean).join('\n\n');
function calLinks(i){
  const q=o=>Object.entries(o).map(([k,v])=>k+'='+encodeURIComponent(v)).join('&');
  const g={action:'TEMPLATE',text:i.title,location:i.venue,details:calBody(i),
           dates:i.allDay?compact(i.ds)+'/'+compact(i.de):local(i.ds)+'/'+local(i.de)};
  if(!i.allDay) g.ctz='America/New_York';
  const ms={path:'/calendar/action/compose',rru:'addevent',subject:i.title,location:i.venue,
            body:calBody(i),startdt:i.ds,enddt:i.de,allday:String(i.allDay)};
  const y={v:60,title:i.title,in_loc:i.venue,desc:calBody(i)};
  if(i.allDay){y.st=compact(i.ds);y.dur='allday';}else{y.st=utc(i.ds);y.et=utc(i.de);}
  return [['Google Calendar','https://calendar.google.com/calendar/render?'+q(g)],
          ['Outlook.com','https://outlook.live.com/calendar/0/deeplink/compose?'+q(ms)],
          ['Outlook / Microsoft 365 (work, school)','https://outlook.office.com/calendar/0/deeplink/compose?'+q(ms)],
          ['Yahoo Calendar','https://calendar.yahoo.com/?'+q(y)]];
}
function calIcs(i){
  const e=s=>s.replace(/\\/g,'\\\\').replace(/([,;])/g,'\\$1').replace(/\r?\n/g,'\\n');
  const L=['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//folkstuff//Folk & Trad Concert Report//EN',
           'BEGIN:VEVENT','UID:'+compact(i.ds)+'-'+i.title.toLowerCase().replace(/[^a-z0-9]+/g,'-').slice(0,40)+'@folkstuff',
           'DTSTAMP:'+utc(new Date().toISOString())];
  if(i.allDay) L.push('DTSTART;VALUE=DATE:'+compact(i.ds),'DTEND;VALUE=DATE:'+compact(i.de));
  else L.push('DTSTART:'+utc(i.ds),'DTEND:'+utc(i.de));
  L.push('SUMMARY:'+e(i.title),'LOCATION:'+e(i.venue),'DESCRIPTION:'+e(calBody(i)));
  if(i.url) L.push('URL:'+i.url);
  L.push('END:VEVENT','END:VCALENDAR');
  return L.join('\r\n')+'\r\n';
}
const calMenu=document.createElement('div'); calMenu.id='calmenu'; calMenu.hidden=true;
calMenu.setAttribute('role','menu'); document.body.appendChild(calMenu);
document.addEventListener('click',ev=>{
  const btn=ev.target.closest('button.cal');
  if(!btn){ if(!calMenu.contains(ev.target)) calMenu.hidden=true; return; }
  if(!calMenu.hidden && calMenu.owner===btn){ calMenu.hidden=true; return; }
  const i=calInfo(btn); calMenu.textContent='';
  const add=(text,href,dl)=>{const a=document.createElement('a'); a.textContent=text; a.href=href;
    a.setAttribute('role','menuitem'); if(dl) a.download=dl; else {a.target='_blank'; a.rel='noopener';}
    a.addEventListener('click',()=>setTimeout(()=>calMenu.hidden=true,0)); calMenu.appendChild(a);};
  for(const [text,href] of calLinks(i)) add(text,href);
  add('Apple Calendar / other (.ics file)',
      URL.createObjectURL(new Blob([calIcs(i)],{type:'text/calendar'})),
      (i.title.replace(/[^\w\- ]+/g,'').trim().slice(0,50)||'event')+'.ics');
  const n=document.createElement('div'); n.className='note';
  n.textContent=i.allDay?'No start time listed, so this is added as an all-day event.'
                        :'The end time is an estimate unless the venue lists one.';
  calMenu.appendChild(n);
  const r=btn.getBoundingClientRect();
  calMenu.style.left=(scrollX+Math.max(4,Math.min(r.left,innerWidth-240)))+'px';
  calMenu.style.top=(scrollY+r.bottom+4)+'px';
  calMenu.hidden=false; calMenu.owner=btn;
});
document.addEventListener('keydown',ev=>{ if(ev.key==='Escape') calMenu.hidden=true; });
"""


def cal_times(e):
    """Start and end for "add to calendar", as ISO strings with the UTC offset
    ("2026-12-04T19:30:00-05:00"), or plain dates for an all-day event (end date exclusive).
    The end comes from a range in the time text ("2-5pm", "11am-6:30pm") if there is one,
    otherwise two hours after the start."""
    d = dt.date.fromisoformat(e["date"])
    if not e["time"]:
        return d.isoformat(), (d + dt.timedelta(days=1)).isoformat()
    tz = TZ or dt.timezone(dt.timedelta(hours=-5))
    start = dt.datetime.combine(d, dt.time.fromisoformat(e["time"]), tz)
    end = start + dt.timedelta(hours=2)
    m = re.search(r"-\s*(\d{1,2})(?::(\d\d))?\s*([ap])m", e.get("timetext", ""), re.I)
    if m:
        h = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
        cand = start.replace(hour=h, minute=int(m.group(2) or 0))
        if cand <= start:
            cand += dt.timedelta(days=1)
        end = cand
    return start.isoformat(), end.isoformat()


def render(events, status, days, rep_days):
    esc = html.escape
    by_day = {}
    for e in events:
        by_day.setdefault(e["date"], []).append(e)
    parts = []
    srcs = []
    places, place_idx, n_item = [], {}, 0
    unmapped = sorted({e["venue"] for e in events if place_of(e["venue"]) is None})
    present = {s for e in events for s in e["src"].split()} | ALWAYS_SHOWN
    for name, url, _ in SOURCES:
        key = re.sub(r"\W+", "", name.lower())
        if key in present:  # else no checkbox: nothing listed right now
            srcs.append(f'<label><input type="checkbox" value="v:{key}" checked> {esc(name)}</label>')
    for day in sorted(by_day):
        d = dt.date.fromisoformat(day)
        label = d.strftime("%A, %b. ") + str(d.day)
        items = []
        for e in sorted(by_day[day], key=lambda e: (e["time"] or "99", e["venue"], e["title"])):
            title = (f'<a class="title" href="{esc(e["url"])}">{esc(e["title"])}</a>'
                     if e["url"] else f'<span class="title">{esc(e["title"])}</span>')
            tm = f' <span class="time">[{esc(e["timetext"])}]</span>' if e["timetext"] else ""
            if e.get("soldout"):  # in place of the tickets button; still links to the ticket page
                link = e.get("tickets") or e["url"]
                tm += (f' <a class="soldout" href="{esc(link)}">sold out</a>' if link
                       else ' <span class="soldout">sold out</span>')
            elif e.get("tickets") and e["tickets"] != e["url"]:
                tm += f' <a class="tix" href="{esc(e["tickets"])}">tickets</a>'
            cs, ce = cal_times(e)
            tm += (f' <button type="button" class="cal" data-ds="{cs}" data-de="{ce}" '
                   f'aria-haspopup="true">+ calendar</button>')
            det = f'<span class="detail">{esc(e["detail"])}</span>' if e["detail"] else ""
            pl = place_of(e["venue"])
            if pl is not None and pl not in place_idx:
                place_idx[pl] = len(places)
                _, pname, lat, lon = PLACES[pl]
                places.append({"name": pname, "lat": lat, "lon": lon})
            n_item += 1
            mapattr = (f' id="e{n_item}" data-p="{place_idx[pl]}" data-d="{d:%a}, {d:%b} {d.day}"'
                       if pl is not None else "")
            items.append(f'<li data-venue="{esc(e["venue"])}" data-src="{e["src"]}" '
                         f'data-tags="{" ".join(e["tags"])}"{mapattr}>{title} - '
                         f'<span class="venue">{esc(e["venue"])}</span>{tm}{det}</li>')
        today = '<span class="today"> — today</span>' if d == TODAY else ""  # the script redoes this
        parts.append(f'<section data-date="{day}"><h2>{esc(label)}{today}</h2><ul>{"".join(items)}</ul></section>')
    # "Every week" box: each recurring event once, grouped by weekday
    weekly = {}
    for e in events:
        if "recurring" in e["tags"]:
            wd = dt.date.fromisoformat(e["date"]).weekday()
            weekly.setdefault(wd, {}).setdefault((e["time"] or "99", e["venue"], e["title"]), e)
    wk_parts = []
    for wd in sorted(weekly):
        items = []
        for _, e in sorted(weekly[wd].items()):
            tm = f' <span class="time">[{esc(e["timetext"])}]</span>' if e["timetext"] else ""
            if "monthly" in e["tags"]:
                tm += ' <span class="time">(monthly)</span>'
            title = (f'<a class="title" href="{esc(e["url"])}">{esc(e["title"])}</a>'
                     if e["url"] else f'<span class="title">{esc(e["title"])}</span>')
            items.append(f'<li data-venue="{esc(e["venue"])}" data-src="{e["src"]}" '
                         f'data-tags="{" ".join(e["tags"])}">{title} - '
                         f'<span class="venue">{esc(e["venue"])}</span>{tm}</li>')
        day_name = dt.date(2024, 1, 1 + wd).strftime("%A")  # 2024-01-01 was a Monday
        wk_parts.append(f'<div class="wd"><h3>{day_name}s</h3><ul>{"".join(items)}</ul></div>')
    weekly_html = (f'<details class="weekly"><summary>Regular events: weekly '
                   f'sessions, jams, and series - click to see list</summary><p class="note">Each is listed once here. Uncheck '
                   f'"recurring events" above to take them out of the day-by-day list. Holidays '
                   f'and skipped weeks show only in the day-by-day list, so check there or with '
                   f'the venue. Weekly and monthly events are filled in {rep_days} days ahead.</p>{"".join(wk_parts)}</details>') if wk_parts else ""
    foot = []
    for name, url, ok, n, err in status:
        foot.append(f'<a href="{esc(url)}">{esc(name)}</a>: ' +
                    (f"{n} listings" if ok else f'<span class="err">could not read ({esc(err)})</span>'))
    stamp = now().strftime("%a %b %d %Y, %I:%M %p").replace(" 0", " ")
    # Contact address for "let me know": set FOLKCAL_CONTACT in the environment (locally, or as
    # a repository variable for the GitHub Actions build). Without it, the link is left out.
    contact = os.environ.get("FOLKCAL_CONTACT", "").strip()
    contact_html = (f', but <a href="mailto:{esc(contact)}?subject=Folk%20%26%20Trad%20Concert%20Report">'
                    f'let me know</a>') if contact else ""
    # name the same venues as the checkboxes
    names = [f'<a href="{esc(url)}">{esc(name)}</a>' for name, url, _ in SOURCES
             if re.sub(r"\W+", "", name.lower()) in present]
    venue_links = (", ".join(names[:-1]) + ", and " + names[-1]) if len(names) > 2 \
        else " and ".join(names)
    map_html = "" if not places else (
        '<div id="mapline"><button id="mapbtn" type="button">Show map</button></div>'
        '<div id="mapbox" class="hidden"><div id="map"></div><p class="mapnote">One dot per venue; '
        'bigger dots have more listings. Point at a dot for its name; click it to see what\'s on there. The checkboxes above '
        'also filter the map.' + (" Not on the map: " + esc("; ".join(unmapped)) + "." if unmapped else "")
        + '</p></div>')
    places_json = json.dumps(places, ensure_ascii=False).replace("</", "<\\/")
    map_privacy = (" If you click \u201cShow map\u201d, your browser then loads the map images "
                   "from OpenStreetMap.") if places else ""
    span = (f"for the next {days} days" if days > 0
            else "as far ahead as the venues have announced")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Folk &amp; Trad Concert Report</title>
<link rel="icon" href="favicon.ico" sizes="32x32"><link rel="icon" href="favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="apple-touch-icon.png"><style>{CSS}</style></head>
<body>
<h1>The Folk &amp; Trad Concert Report</h1>
<p class="sub">Folk, traditional, and roots music around Somerville and Cambridge, {span}, gathered from
the venues' own calendars: {venue_links}. Lineups and times change, so please check the venue's
site before you go, and get tickets from the venue.</p>
<div class="controls">{''.join(srcs)}
<span><button type="button" data-venues="on">all venues</button>
<button type="button" data-venues="off">no venues</button></span>
<label><input type="checkbox" value="opt:recurring" checked> recurring events</label>
<a href="events.ics">calendar (.ics)</a></div>
{map_html}
{weekly_html}
<p id="none" class="hidden">Nothing to show with these choices: check a venue above, or press
"all venues".</p>
{''.join(parts) or '<p>No events found.</p>'}
<footer>Updated {esc(stamp)}.<br>{'<br>'.join(foot)}<br><br>
This page is an independent listing, not connected with any of these venues; the listings are
theirs. Spot a mistake? The venue's own site is the authority{contact_html}.
This is a not-for-profit hobby project. The page has no ads, tracking, or analytics, and collects
nothing about its visitors; your checkbox choices are saved only in your own browser.{map_privacy}<br><br>
You might also be interested in my <a href="https://erich666.github.io/facone/">Folk Arts Center calendar page</a>,
or my <a href="https://erich666.github.io/boston_song_sessions/">Boston song sessions list</a> of pub sings and chantey sings.<br>
Other calendars (by others): <a href="https://bostonshows.org">music around Boston</a>;
<a href="https://bostonjazzcalendar.com/">jazz around Boston</a>.
<div class="repo">Source code, documentation, and how to add a venue:
<a href="https://github.com/erich666/folkstuff">github.com/erich666/folkstuff</a></div></footer>
<script>const P={places_json};{JS}{CAL_JS}{MAP_JS}</script>
</body></html>
"""


def ics(events):
    def x(s):
        return re.sub(r"([,;\\])", r"\\\1", s).replace("\n", "\\n")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//folkcal//EN", "X-WR-CALNAME:Folk & Trad"]
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for i, e in enumerate(events):
        if "nonmusic" in e["tags"]:
            continue
        d = e["date"].replace("-", "")
        lines += ["BEGIN:VEVENT", f"UID:{d}-{abs(hash((e['title'], e['venue'], e['time'])))}@folkcal",
                  f"DTSTAMP:{stamp}"]
        if e["time"]:
            lines.append(f"DTSTART;TZID=America/New_York:{d}T{e['time'].replace(':', '')}00")
        else:
            lines.append(f"DTSTART;VALUE=DATE:{d}")
        lines += [f"SUMMARY:{x(e['title'])} - {x(e['venue'])}",
                  f"LOCATION:{x(e['venue'])}", f"DESCRIPTION:{x(e['detail'])}"]
        if e["url"]:
            lines.append(f"URL:{e['url']}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def merge_bcmfest(events):
    """Passim's own list titles every BCMFest show "Boston Celtic Music Festival", with the
    show's name in the description ("Roots & Branches"). Pair each festival card with the
    Passim listing that names it, or failing that, one at the same date, time and kind of
    venue. Keep Passim's date and time, which come from its ticketing (the two pages don't
    always agree), and take the festival's name and lineup. Never pair on a near date alone:
    that has put shows on the wrong day. An unpaired show is just listed as each page has it."""
    fest = [e for e in events if e["src"] == "bcmfest"]
    generic = [e for e in events if e["src"] == "clubpassim"
               and re.search(r"celtic music festival|bcmfest", e["title"], re.I)]
    plain = lambda t: " ".join(re.findall(r"\w+", t.lower()))
    day = lambda e: dt.date.fromisoformat(e["date"])

    def named(card, p):
        name = plain(re.sub(r"^BCMFest:\s*", "", card["title"]))
        return (name and f" {name} " in f" {plain(p['detail'])} "
                and abs((day(p) - day(card)).days) <= 7)

    def same_slot(card, p):
        return ((p["date"], p["time"]) == (card["date"], card["time"])
                and (p["venue"] == "Club Passim") == (card["venue"] == "Club Passim"))

    drop, done = set(), set()
    for match in (named, same_slot):
        for card in fest:
            if id(card) in done:
                continue
            best = next((p for p in generic if id(p) not in drop and match(card, p)), None)
            if not best:
                continue
            drop.add(id(best))
            done.add(id(card))
            card.update(date=best["date"], time=best["time"], timetext=best["timetext"])
            if best.get("soldout"):  # Passim's listing knows whether it's sold out
                card["soldout"] = True
    return [e for e in events if id(e) not in drop]


def mark_sold_out_24hm(events):
    """The Burren and McCarthy's sell tickets through 24 Hour Music. Its ticket page loads the
    list of shows (one per show time) from performancelist.asp as JSON, with a status such as
    "SaleIcon": "sold out" or "buy tickets". Mark the matching listings sold out."""
    from concurrent.futures import ThreadPoolExecutor
    ids = {}
    for e in events:
        m = re.search(r"tickets\.24hourmusic\.com/eventperformances\.asp\?evt=(\d+)", e.get("tickets", ""))
        if m:
            ids.setdefault(m.group(1), []).append(e)

    def shows(evt):
        url = ("https://tickets.24hourmusic.com/include/widgets/events/performancelist.asp?"
               f"fromDate=&toDate=&venue=0&city=&swEvent={evt}&category=0&searchString=&searchType=0"
               "&showHidden=1&showPackages=0&action=perf&listPageSize=30&listMaxSize=0&page=1&cp=0")
        try:
            return evt, json.loads(fetch(url)).get("performance", [])
        except Exception:
            return evt, []  # can't tell: leave the listing as it is

    with ThreadPoolExecutor(max_workers=6) as pool:
        for evt, perfs in pool.map(shows, ids):
            status = {}
            for p in perfs:
                try:
                    when = dt.datetime.strptime(p["PerformanceDateTime"], "%A, %B %d, %Y %I:%M:%S %p")
                except (KeyError, ValueError):
                    continue
                sold = "sold" in f'{p.get("SaleIcon", "")} {p.get("DisplayIcon", "")}'.lower()
                status[(when.date().isoformat(), when.strftime("%H:%M"))] = sold
                status.setdefault((when.date().isoformat(), None), sold)
            for e in ids[evt]:
                sold = status.get((e["date"], e["time"]), status.get((e["date"], None)))
                if sold:
                    e["soldout"] = True
    return events


def mark_sold_out_gal(events):
    """Global Arts Live sells through Tessitura (my.globalartslive.org/<id>). An available show's
    page offers "Choose from Available Items". Mark a show sold out only when its page says
    "sold out" and offers nothing to buy, so a passing mention of "sold out" can't trip it."""
    from concurrent.futures import ThreadPoolExecutor
    todo = [e for e in events if "my.globalartslive.org/" in e.get("tickets", "")]

    def check(e):
        try:
            page = fetch(e["tickets"])
        except Exception:
            return  # can't tell: leave the listing as it is
        text = clean(re.sub(r"(?s)<(script|style)[^>]*>.*?</\1>", "", page))
        if re.search(r"sold\s*out", text, re.I) and "Choose from Available Items" not in text:
            e["soldout"] = True

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(check, todo))
    return events


PLACEHOLDER = r"\s*((club|venue|we're|we are)\s+)?closed\b|\s*no (event|show)s?\b|\s*private (event|party)\b"


def mark_recurring(events, min_count=4):
    """Tag as recurring the same act at the same venue, weekday and time on min_count or more
    dates. (Four, so a run of shows - e.g. three Saturday matinees - doesn't count.)"""
    groups = {}
    for e in events:
        wd = dt.date.fromisoformat(e["date"]).weekday()
        groups.setdefault((e["src"], e["venue"], e["title"].lower(), wd, e["time"]), []).append(e)
    for g in groups.values():
        if len(g) >= min_count:
            for e in g:
                if "recurring" not in e["tags"]:
                    e["tags"] = sorted(e["tags"] + ["recurring"])
    return events


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=0,
                    help="list only this many days ahead (default: everything the venues have announced)")
    ap.add_argument("--repeat-days", type=int, default=REPEAT_DAYS,
                    help=f"how far ahead to fill in weekly and monthly repeats (default {REPEAT_DAYS})")
    ap.add_argument("--out", default=str(OUT), help="folder to write the page into")
    ap.add_argument("--open", action="store_true", help="open the page in a browser when done")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    # Venues' own listings are kept as far ahead as they go; repeats the script fills in itself
    # (McCarthy's repeating events, the Druid's weekly hours) stop at --repeat-days.
    end = TODAY + dt.timedelta(days=a.days) if a.days > 0 else dt.date.max
    rep_days = min(a.repeat_days, a.days) if a.days > 0 else a.repeat_days
    events, status = [], []
    for name, url, reader in SOURCES:
        key = re.sub(r"\W+", "", name.lower())
        try:
            got = [e for e in reader(rep_days) if TODAY.isoformat() <= e["date"] <= end.isoformat()]
            if not got and key not in SEASONAL:  # an empty answer means something went wrong
                raise ValueError("no events found")
            for e in got:
                e["src"] = key
            events += got
            status.append((name, url, True, len(got), ""))
            print(f"{name}: {len(got)} events")
        except Exception as ex:  # keep going with the other venues
            status.append((name, url, False, 0, f"{type(ex).__name__}: {ex}"))
            print(f"{name}: FAILED - {ex}", file=sys.stderr)
    events = mark_recurring(merge_revels(merge_davis(merge_bcmfest(events))))
    shown_events = [e for e in events if "folk" in e["tags"] and "nonmusic" not in e["tags"]]
    mark_sold_out_24hm(shown_events)  # only listings that will be shown, to keep requests down
    mark_sold_out_gal(shown_events)
    # This page is about folk & trad: keep only music tagged folk (see tag()), and drop
    # placeholders such as Passim's "club closed" on holidays
    events = [e for e in events if "folk" in e["tags"] and "nonmusic" not in e["tags"]
              and not re.match(PLACEHOLDER, e["title"], re.I)]
    shown = {}
    for e in events:
        for s in e["src"].split():
            shown[s] = shown.get(s, 0) + 1
    status = [(n, u, ok, shown.get(re.sub(r"\W+", "", n.lower()), 0) if ok else 0, err)
              for n, u, ok, _, err in status]
    # drop exact duplicates
    seen, uniq = set(), []
    for e in sorted(events, key=lambda e: (e["date"], e["time"], e["venue"])):
        k = (e["date"], e["time"], e["venue"], e["title"].lower())
        if k not in seen:
            seen.add(k)
            uniq.append(e)
    # files kept with the script that the page uses: the map code and the tab icons
    here = Path(__file__).resolve().parent
    if out.resolve() != here:
        import shutil
        if (here / "leaflet").is_dir():
            shutil.copytree(here / "leaflet", out / "leaflet", dirs_exist_ok=True)
        for f in ("favicon.svg", "favicon.ico", "apple-touch-icon.png"):
            if (here / f).exists():
                shutil.copy2(here / f, out / f)
    (out / "index.html").write_text(render(uniq, status, a.days, rep_days), encoding="utf-8")
    (out / "events.json").write_text(json.dumps(uniq, indent=1, ensure_ascii=False), encoding="utf-8")
    (out / "events.ics").write_text(ics(uniq), encoding="utf-8", newline="")
    print(f"Wrote {out / 'index.html'} ({len(uniq)} events)")
    if a.open:
        webbrowser.open((out / "index.html").as_uri())
    if not any(ok for _, _, ok, _, _ in status):
        # Every venue failed (network down?): signal failure so a scheduled
        # publish keeps the previous page instead of an empty one.
        sys.exit("No venue could be read.")


if __name__ == "__main__":
    main()
