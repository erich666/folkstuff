#!/usr/bin/env python3
"""
folkcal.py - build a WMBR-style "concert report" for Boston-area folk & trad music.

Run:   python folkcal.py            (writes index.html, events.json, events.ics next to this file)
       python folkcal.py --days 45  (how far ahead to list; default 60)
       python folkcal.py --open     (also open the page in your browser)

Uses only the Python standard library. Each venue has its own small reader function
below; if a venue changes its site, only that function needs fixing, and the page
still builds from the others (failures are noted at the bottom of the page).
"""
import argparse, datetime as dt, html, json, re, sys, urllib.request, webbrowser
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


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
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


def fmt_time(t):
    if t is None:
        return ""
    h = t.hour % 12 or 12
    return f"{h}{':%02d' % t.minute if t.minute else ''}{'am' if t.hour < 12 else 'pm'}"


def event(date, time, title, venue, *, timetext=None, detail="", url="", tags=()):
    return {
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
             r"western swing|bal folk|klezmer|gypsy jazz|django"
NONMUSIC_WORDS = r"trivia|comedy|karaoke|line danc|bingo|quiz|stand[- ]?up|spins\b|\bdj\b"


def tag(e, extra=()):
    text = f"{e['title']} {e['detail']} {' '.join(extra)}".lower()
    tags = set(e["tags"]) | set(extra)
    if re.search(NONMUSIC_WORDS, text):
        tags.add("nonmusic")
    if re.search(TRAD_WORDS, text):
        tags.add("folk")
    if re.search(r"\bsession\b|\bjam\b", e["title"].lower()):
        tags.add("session")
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
        out.append(tag(event(date, time, title, venue, timetext=ttxt, detail=detail, url=url,
                             tags=["folk"]), [c.lower() for c in cats]))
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
                price = "SOLD OUT"
            detail = " · ".join(x for x in [clean(ev.get("detail")), price] if x)
            cats = [c.lower() for c in (ev.get("cats") or {}).values()]
            out.append(tag(event(d.date(), d.time(), title, venue, detail=detail,
                                 url=ev.get("permalink", ""), tags=["folk"]), cats))
    return out


# --------------------------------------------------------------------------------------
# The Burren (Davis Sq., Somerville) - hand-made HTML table: HEADER day, Room, Time, BAND, Text
# --------------------------------------------------------------------------------------
BURREN_URL = "https://www.burren.com/music.html"


def read_burren():
    s = fetch(BURREN_URL)
    out, date, room, cur = [], None, "", None
    for cls, body in re.findall(
            r'class="(HEADER|Room|Time|BAND|Text)"\s*>(.*?)</(?:td|span)>', s, re.S):
        txt = clean(body)
        if cls == "HEADER":
            m = re.match(r"\w+DAY\s+([A-Z]+)\s+(\d+)", txt, re.I)
            date = guess_year(MONTHS.get(m.group(1).lower()[:3], 0), int(m.group(2))) if m else None
        elif cls == "Room":
            room = txt.title().replace("The ", "")
        elif cls == "Time":
            cur = {"time": txt}
        elif cls == "BAND" and cur is not None and txt and date:
            cur["title"] = txt
            t, ttxt = parse_time(cur["time"])
            e = event(date, t, txt, f"Burren {room}".strip(), timetext=ttxt, url=BURREN_URL)
            out.append(e)
            cur = None
        elif cls == "Text" and out and txt and not out[-1]["detail"]:
            out[-1]["detail"] = txt
    for e in out:
        # Burren titles are ALL CAPS; soften them, but keep a leading series name as-is
        e["title"] = re.sub(r"[A-Z][A-Z'&.\-]*(?:\s+[A-Z][A-Z'&.\-]*)*",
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
        if len(desc) > 160:
            desc = desc[:157].rsplit(" ", 1)[0] + "…"
        for d, tt in occ:
            out.append(tag(event(d, tt, ev["name"], venue, detail=desc, url=MCC_PAGE),
                           ["session"] if "session" in typ.lower() else []))
    return out


# --------------------------------------------------------------------------------------
# Page output
# --------------------------------------------------------------------------------------
SOURCES = [
    ("Club Passim", PASSIM_URL, lambda days: read_passim()),
    ("The Burren", BURREN_URL, lambda days: read_burren()),
    ("McCarthy's & Toad", MCC_PAGE, read_mccarthys),
]

CSS = """
body{font:16px/1.45 Georgia,'Times New Roman',serif;max-width:52rem;margin:0 auto;padding:1rem 1.25rem 3rem;
     color:#222;background:#fdfbf6}
h1{font-size:1.7rem;margin:.5rem 0 .2rem;color:#5a2a0c}
.sub{color:#666;margin:0 0 1rem;font-size:.95rem}
.controls{position:sticky;top:0;background:#fdfbf6;padding:.5rem 0;border-bottom:1px solid #ddd;
          font:14px/1.6 system-ui,sans-serif;display:flex;flex-wrap:wrap;gap:.25rem 1rem;z-index:1}
.controls label{white-space:nowrap;cursor:pointer}
h2{font-size:1.1rem;margin:1.4rem 0 .3rem;color:#5a2a0c;border-bottom:1px solid #e3d9c6}
ul{list-style:none;margin:0;padding:0}
li{margin:.2rem 0 .45rem;padding-left:1.1rem;text-indent:-1.1rem}
li::before{content:"\\2022";color:#a0522d;display:inline-block;width:1.1rem;text-indent:0}
.title{font-weight:bold;color:#222;text-decoration:none}
a.title:hover{text-decoration:underline}
.venue{color:#5a2a0c}
.time{color:#555}
.detail{display:block;color:#666;font-size:.88rem;text-indent:0}
.hidden{display:none}
footer{margin-top:2rem;color:#777;font-size:.85rem;font-family:system-ui,sans-serif}
footer .err{color:#a00}
"""

JS = """
const boxes=[...document.querySelectorAll('.controls input')];
function apply(){
  const on=Object.fromEntries(boxes.map(b=>[b.value,b.checked]));
  document.querySelectorAll('li[data-venue]').forEach(li=>{
    const t=li.dataset.tags.split(' ');
    let show=on['v:'+li.dataset.src];
    if(!on['opt:nonmusic'] && t.includes('nonmusic')) show=false;
    if(on['opt:folkonly'] && !t.includes('folk')) show=false;
    if(!on['opt:sessions'] && t.includes('session')) show=false;
    li.classList.toggle('hidden',!show);
  });
  document.querySelectorAll('section').forEach(s=>
    s.classList.toggle('hidden',!s.querySelector('li:not(.hidden)')));
  localStorage.setItem('folkcal',JSON.stringify(on));
}
try{const s=JSON.parse(localStorage.getItem('folkcal')||'{}');boxes.forEach(b=>{if(b.value in s)b.checked=s[b.value]})}catch(e){}
boxes.forEach(b=>b.addEventListener('change',apply));apply();
"""


def render(events, status, days):
    esc = html.escape
    by_day = {}
    for e in events:
        by_day.setdefault(e["date"], []).append(e)
    parts = []
    srcs = []
    for name, url, _ in SOURCES:
        key = re.sub(r"\W+", "", name.lower())
        srcs.append(f'<label><input type="checkbox" value="v:{key}" checked> {esc(name)}</label>')
    for day in sorted(by_day):
        d = dt.date.fromisoformat(day)
        label = d.strftime("%A, %b. ") + str(d.day) + (" — today" if d == TODAY else "")
        items = []
        for e in sorted(by_day[day], key=lambda e: (e["time"] or "99", e["venue"], e["title"])):
            title = (f'<a class="title" href="{esc(e["url"])}">{esc(e["title"])}</a>'
                     if e["url"] else f'<span class="title">{esc(e["title"])}</span>')
            tm = f' <span class="time">[{esc(e["timetext"])}]</span>' if e["timetext"] else ""
            det = f'<span class="detail">{esc(e["detail"])}</span>' if e["detail"] else ""
            items.append(f'<li data-venue="{esc(e["venue"])}" data-src="{e["src"]}" '
                         f'data-tags="{" ".join(e["tags"])}">{title} - '
                         f'<span class="venue">{esc(e["venue"])}</span>{tm}{det}</li>')
        parts.append(f'<section><h2>{esc(label)}</h2><ul>{"".join(items)}</ul></section>')
    foot = []
    for name, url, ok, n, err in status:
        foot.append(f'<a href="{esc(url)}">{esc(name)}</a>: ' +
                    (f"{n} listings" if ok else f'<span class="err">could not read ({esc(err)})</span>'))
    stamp = now().strftime("%a %b %d %Y, %I:%M %p").replace(" 0", " ")
    names = [f'<a href="{esc(url)}">{esc(name)}</a>' for name, url, _ in SOURCES]
    venue_links = (", ".join(names[:-1]) + ", and " + names[-1]) if len(names) > 2 \
        else " and ".join(names)
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Folk &amp; Trad Concert Report</title><style>{CSS}</style></head>
<body>
<h1>The Folk &amp; Trad Concert Report</h1>
<p class="sub">Folk, traditional, and roots music around Boston for the next {days} days, gathered from
the venues' own calendars: {venue_links}. Lineups and times change, so please check the venue's
site before you go, and get tickets from the venue.</p>
<div class="controls">{''.join(srcs)}
<label><input type="checkbox" value="opt:sessions" checked> sessions &amp; jams</label>
<label><input type="checkbox" value="opt:folkonly"> folk/trad only</label>
<label><input type="checkbox" value="opt:nonmusic"> trivia, comedy, etc.</label>
<a href="events.ics">calendar (.ics)</a></div>
{''.join(parts) or '<p>No events found.</p>'}
<footer>Updated {esc(stamp)}.<br>{'<br>'.join(foot)}<br><br>
This page is an independent listing, not connected with any of these venues; the listings are
theirs. Spot a mistake? The venue's own site is the authority.
<a href="https://github.com/erich666/folkstuff">Source code and how it works</a>.</footer>
<script>{JS}</script>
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


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=60, help="how many days ahead to list (default 60)")
    ap.add_argument("--out", default=str(OUT), help="folder to write the page into")
    ap.add_argument("--open", action="store_true", help="open the page in a browser when done")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    end = TODAY + dt.timedelta(days=a.days)
    events, status = [], []
    for name, url, reader in SOURCES:
        key = re.sub(r"\W+", "", name.lower())
        try:
            got = [e for e in reader(a.days) if TODAY.isoformat() <= e["date"] <= end.isoformat()]
            for e in got:
                e["src"] = key
            events += got
            status.append((name, url, True, len(got), ""))
            print(f"{name}: {len(got)} events")
        except Exception as ex:  # keep going with the other venues
            status.append((name, url, False, 0, f"{type(ex).__name__}: {ex}"))
            print(f"{name}: FAILED - {ex}", file=sys.stderr)
    # drop exact duplicates
    seen, uniq = set(), []
    for e in sorted(events, key=lambda e: (e["date"], e["time"], e["venue"])):
        k = (e["date"], e["time"], e["venue"], e["title"].lower())
        if k not in seen:
            seen.add(k)
            uniq.append(e)
    (out / "index.html").write_text(render(uniq, status, a.days), encoding="utf-8")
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
