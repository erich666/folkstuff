# folkstuff: the Folk & Trad Concert Report

A small script that builds a one-page listing of upcoming folk, traditional and roots music around
Boston, in the spirit of WMBR's [Rock/Pop/Punk Concert Report](https://wmbr.org/cr.html), which
doesn't cover this kind of music.

It reads the venues' own websites and writes a plain static web page, organized by day:

> **Saturday, Nov. 28**
> • **Bigfoot Research Organization** - Club Passim [7pm]
> • **Irish Session** - Burren Front Room [9:30pm]

## Venues covered

| Venue | Source it reads |
|---|---|
| [Club Passim](https://www.passim.org/live-music/) (Cambridge), including Passim Presents shows elsewhere | The live-music page. The first week is HTML; the rest of the schedule is JSON embedded in the page's "See More" script. |
| [The Burren](https://www.burren.com/music.html) (Davis Sq., Somerville), front and back rooms | The music page's HTML table. |
| [McCarthy's & Toad](https://www.mccarthystoad.com/calendar) (Porter Sq., Cambridge), session table, Toad stage, upstairs | The JSON feed behind the calendar widget (Elfsight). Weekly and monthly repeats, skipped dates and rescheduled dates are worked out by the script. |
| [The Druid](https://druidpub.com/music) (Inman Sq., Cambridge) | Its site lists no individual events, only weekly music hours ("Monday, Wednesday & Thursday 8pm onwards · Saturday 4pm onwards · Sunday 12pm onwards"). The script finds that line in the site's JavaScript and makes a weekly "Live music" listing for each of those days, so changes to the hours carry through. If the line can't be found, the footer shows the Druid as failed instead of listing stale hours. |
| [St. Brigid's Well](https://www.instagram.com/saintbrigidswell/) (525 Medford St., Magoun Sq., Somerville) | **Not read automatically.** The pub posts its weekly sessions only on Instagram, so they are a small table in the script, `BRIGID_SESSIONS`: Tuesday 7pm, Saturday and Sunday 1:30pm, from its [December 2026 post](https://www.instagram.com/p/DgiwKtPvCWi/). When they change, edit the table and `BRIGID_AS_OF`, which each listing shows. |
| [BCMFest](https://www.passim.org/bcmfest/), Passim's Boston Celtic Music Festival (January) | The ticket cards at the bottom of the current year's festival page. Passim's own list shows festival nights only as "Boston Celtic Music Festival", so the script merges the two, matching the show names in Passim's descriptions: date and time from Passim's listing, name and lineup from the festival page. |
| [Arts at the Armory](https://artsatthearmory.org/upcoming-events/) (Somerville) | Its calendar feed (`events.ics`). Only folk-flavored music events are kept; see below. |
| [Somerville Theatre](https://www.somervilletheatre.com/events/) and its [Crystal Ballroom](https://www.crystalballroomboston.com/events/) (Davis Sq., Somerville), one checkbox | Each site's events page (title, date, time, Ticketmaster link). Most shows there are rock, comedy and film, and titles rarely say what kind of music it is, so each show's own page is read for folk words (about 30 page fetches per run). |
| [Global Arts Live](https://www.globalartslive.org/) (Boston and Cambridge) | Its home page, which lists the season with date, time and stage. For shows whose title and blurb don't say, the show's own page is read for folk words. |
| [Revels](https://revels.org/shows-events/) (Midwinter Revels, pub sings, chantey sings, RiverSing...) | The request behind its events page, which returns each upcoming event's title, date or date range, and link. Event pages have no structured time or venue, so the venue is guessed from known hall names on the page. |

Each source has its own checkbox at the top of the page.

**Overlaps:** when another source already lists a Revels event (for example a
Revels chantey sing in the Burren's calendar), that listing is kept, since it has exact times, and it counts for both sources: it shows if either checkbox is
on. A Revels event no other source lists appears on its own; a multi-day run appears once, on its
first day (or today, once it has started), with the date range. That includes the Midwinter Revels
at Sanders Theatre: the Harvard Box Office isn't read, so its performance times aren't listed.

Somerville Theatre and the Crystal Ballroom also host BCMFest and Global Arts Live shows. Those
are listed once, from BCMFest or Global Arts Live, and count for both checkboxes in the same way.

Passim's other festival, campfire., isn't read separately: its shows appear in Passim's regular
listings when scheduled.

## Running it

Needs Python 3.9 or later. Nothing else to install.

```
python folkcal.py            # writes index.html, events.json, events.ics next to the script
python folkcal.py --open     # ...and opens the page in your browser
python folkcal.py --days 30  # list only 30 days ahead (default: everything announced)
python folkcal.py --out C:\some\folder   # write the output somewhere else
```

On Windows you can double-click `update-folkcal.bat` instead, which refreshes the page and opens it.

### What you get

- **`index.html`**: the page, which lists only folk and traditional music (see
  [How it decides what's "folk"](#how-it-decides-whats-folk)). Checkboxes at the top filter by
  venue and show or hide recurring events. A venue with nothing listed at the moment gets no
  checkbox, except Revels, whose events come and go with the seasons (`ALWAYS_SHOWN`). **all venues** and **no venues** buttons turn every venue checkbox on or off ("all
  venues" is also the reset; "no venues" then one checkbox shows a single venue). The page
  remembers your choices in the browser.

  Each event's name links to the venue's page for it. Where the venue gives a separate ticket
  page (the Burren, Club Passim, Global Arts Live, Somerville Theatre and the Crystal Ballroom, and McCarthy's shows with a "Buy Tickets"
  button, mostly upstairs concerts), a small **tickets** button follows the time.

  Every listing also has a **+ calendar** button. It opens a menu that adds that one event to
  Google Calendar, Outlook.com, Outlook / Microsoft 365, or Yahoo Calendar (each opens that
  service's new-event form, filled in), or downloads a one-event `.ics` file for Apple Calendar
  and anything else. The `.ics` file is made in the browser when clicked, so nothing extra is
  stored on the site. The end time comes from a listed range ("2-5pm") if there is one,
  otherwise two hours after the start; events with no start time are added as all-day events.
  BCMFest names already link straight to their ticket pages.

  Sold-out shows get a gray **SOLD OUT** badge instead, still linking to the ticket page:

  - **Club Passim**: its listings say which shows are sold out. BCMFest concerts at Passim take
    that from Passim's listing.
  - **The Burren and McCarthy's** (tickets through 24 Hour Music): the script asks the ticket
    site for each listed show's status, the same request its ticket page makes, which gives
    each show time separately.
  - **Global Arts Live**: the show's ticket page is checked; it counts as sold out only if it
    says "sold out" and offers no tickets.
  - Not checked: Somerville Theatre, the Crystal Ballroom and BCMFest shows sold on Ticketmaster
    (which blocks automated reading), Arts at the
    Armory (no sales status in its feed, and various outside ticket sellers), Revels, and the Druid
    and St. Brigid's Well (no tickets).

  A **Show map** button opens a map of the venues: one dot per venue, bigger for more listings,
  following the checkboxes. Pointing at a dot shows the venue's name; clicking it lists what's on there, with each date linking to its
  listing. The map uses [Leaflet](https://leafletjs.com/), kept in the `leaflet` folder and copied
  next to the page, and loads OpenStreetMap's map images only when the button is pressed. Venue
  locations are the `PLACES` table in `folkcal.py`; a listing whose venue isn't in it is left off
  the map, and the note under the map names it. To add a venue, add its name pattern and
  coordinates (from its street address on openstreetmap.org).

  A collapsible **Regular events** box lists each recurring session, jam or series once, by
  weekday. Unchecking "recurring events" removes them from the day-by-day list, which roughly
  halves it, while the box still shows them. An event counts as recurring when the venue's calendar
  says it repeats (McCarthy's), its description says "weekly" (the Burren), or the same act plays
  the same venue on the same weekday and time on 4 or more dates. Holidays and skipped weeks show
  only in the day-by-day list.
- **`events.ics`**: the same listings as a calendar file, for importing into or subscribing from
  Google Calendar, Outlook, Apple Calendar, etc.
- **`events.json`**: the raw data, if you want to do something else with it.

**How far ahead:** every listing a venue has announced is shown, however far off (shows go on
sale months ahead). The exception is repeats the script fills in itself, McCarthy's weekly and
monthly events and the Druid's music hours, which would otherwise go on forever: those are filled
in 60 days ahead (`--repeat-days` to change it).

The page marks "today" and hides days already past using the visitor's clock (in Boston time),
so it stays right even if a day's rebuild runs late.

These three files are generated, so they are not kept in the repository.

The tab icon (a fiddle and bow) is `favicon.svg`, with `favicon.ico` and `apple-touch-icon.png`
made from it for older browsers and phone home screens. They and the `leaflet` folder are copied
next to the page when it's written to another folder.

## Putting it on a website

### The published page

**https://erich666.github.io/folkstuff/** is rebuilt automatically by GitHub Actions
([`.github/workflows/publish.yml`](.github/workflows/publish.yml)):

- daily at about 4–5am Boston time, and again at about 10–11am, since GitHub sometimes delays
  or skips scheduled runs,
- on every push to `main`,
- and whenever you press **Run workflow** on the repository's Actions tab.

A page that times out or answers "busy" is tried up to three times, a few seconds apart, so a
brief hiccup at a venue's site doesn't drop it from that day's page. A venue that returns no
events at all is reported in the footer as unread, except Revels and BCMFest, which are seasonal.

If no venue at all can be read, the run fails and the previous page stays up. If only some venues
fail, the page is published with the rest, and its footer says which venue failed. GitHub emails
the repository owner when a run fails.

The footer's "let me know" link uses the address in the `FOLKCAL_CONTACT` setting, so the
address isn't written into the code. For the published page it's a repository variable
(Settings → Secrets and variables → Actions → Variables, or
`gh variable set FOLKCAL_CONTACT --repo erich666/folkstuff`). For a local build, set the
environment variable of the same name. Without it, the page leaves the link out.

GitHub pauses scheduled workflows in a repository with no activity for 60 days, and this build
makes no commits. So each run also has a small **keepalive** job that re-enables the workflow,
which restarts that 60-day count; the daily rebuild keeps going without anyone needing to push.
If the page ever does stop updating (the "Updated" date at the bottom gets old), open the
Actions tab, select "Build and publish page", and enable it or press **Run workflow**; pushing
any commit also restarts it.

### Other hosting

The output is static, so any web host works.

- **Run it on the web host**, if it allows scheduled jobs and has Python 3:
  `python3 /path/to/folkcal.py --out /path/to/public_html/folk` once a day from cron.
- **Run it on your own computer and upload** the output. On Windows, Task Scheduler can run
  `update-folkcal.bat` (or `python folkcal.py --out ...`) daily, followed by your usual upload step.

Please keep the note on the page telling readers to check with the venue before going, and link
back to the venues, as WMBR does.

## How it decides what's "folk"

Each listing gets tags from simple keyword matching in its title and description (see `TRAD_WORDS`,
`NONMUSIC_WORDS` and `tag()` in `folkcal.py`). **Only listings tagged `folk` and not `nonmusic`
are published**; everything else is dropped from the page, the calendar file and the data file.

- `folk`: words like Irish, Scottish, Celtic, session, trad, traditional, fiddle, old-time,
  bluegrass, folk, contra, Americana, roots, string band, banjo, gypsy jazz, Revels, pub sing,
  plus words for traditional music from elsewhere (Tuvan, pizzica, talharpa, griot, kora...) and
  the Burren's Celtic "Brian O'Donovan Legacy Series". Everything from Passim, BCMFest, Revels,
  the Druid and the Armory's chosen events counts as folk.
- `nonmusic`: trivia, comedy, karaoke, line dancing, DJ nights, poetry, lectures, circus, and so
  on. This wins over `folk`.
- Where a listing's own page is read (Global Arts Live, Somerville Theatre & Crystal Ballroom, the
  Armory's descriptions), a stricter list, `DESC_WORDS`, is used on the description: "folk",
  "traditional music", Celtic, Irish, bluegrass, old-time, griot, kora, sevdah... Descriptions
  use words like "tradition", "session" and "acoustic" for all kinds of music, jazz included.
- `session`: "session" or "jam" in the title (kept in the data, not used on the page).
- `recurring`: see the Regular events box above.

Keyword matching will sometimes guess wrong. If a folk act is missing, add a word from its title
or description (or its name) to `TRAD_WORDS`; if something non-folk gets through, make the word
that let it in more specific. Venues that are mostly other kinds of music (Global Arts Live, Somerville Theatre & Crystal
Ballroom, Toad) contribute only what matches.

**Arts at the Armory** hosts a lot besides music (markets, comedy, film, dance), so only some of
its events are listed: anything whose title matches `ARMORY_PICKS` (Pub Sing, Windborne, shape-note,
shanties, ceili, contra, ukulele, honky-tonk...), plus music events whose title has a folk word or
whose description has a stronger one (`DESC_WORDS`: folk, Celtic, Irish, bluegrass,
old-time, fiddle...). To always include a particular act or series, add its name to `ARMORY_PICKS`.

## Adding a venue

Each venue is one function (`read_passim`, `read_burren`, `read_gal`, ...) that returns a list
of events built with `event(date, time, title, venue, ...)` and passed through `tag()`. Helpers
exist for common cases, such as `ics_events()`, which reads a calendar feed (`.ics`). To add one:

1. Look at the venue's calendar page. Check first for structured data: embedded JSON, a JSON-LD
   `<script type="application/ld+json">`, an `.ics` feed, a WordPress events API, or the feed
   behind a calendar widget. These are much sturdier than scraping HTML.
2. Write a `read_<venue>()` function.
3. Add it to the `SOURCES` list. It automatically gets a checkbox on the page.

Good candidates: Boston-area folk societies and coffeehouses, contra dance series, A Christmas Celtic Sojourn.

## Known limitations

- **Venue sites change.** These are ordinary web pages, not official feeds. When a venue redesigns,
  its reader breaks. The page still builds from the other venues, and its footer says which venue
  could not be read and why.
- **The venues' own mistakes come through.** For example, at the time of writing McCarthy's lists
  its Tuesday family session at 7am, probably meant to be 7pm.
- **Years are guessed** for the Burren and for Passim's first week, since those pages show dates
  without a year. The script picks the year that puts the date closest to today.
- The script identifies itself with its own User-Agent and fetches each venue page once per run.
  Once a day is plenty.

## License

MIT; see [LICENSE](LICENSE). Event listings belong to the venues.
