# CORE: Cognitive Organizer & Reminder Engine

A local-first planner for your PC. It reads (and, if you ask, edits) your Google Calendar, keeps your tasks, and works out **what to do now and when to leave**. Everything lives on your computer. The desk device (ESP32 and LED ring) is on hold; for now CORE is a desktop program with a browser control panel and a tray icon.

## Start it (Windows)

Double-click **`Start CORE.bat`**. It finds your `.venv-core` Python, installs the packages the first time, and opens the control panel at `http://127.0.0.1:8765`. Close its window to stop CORE. For a desktop icon: right-click `Start CORE.bat`, Show more options, Send to, Desktop (create shortcut).

To run it from a terminal instead, from the `desktop` folder: `python -m core` (same as `python -m core panel`).

### First-time setup

1. Install Python 3.12+ from python.org (tick "Add Python to PATH").
2. Put your Google OAuth `credentials.json` (a "Desktop app" client) in `%APPDATA%\CORE\`. Paste `%APPDATA%` into the File Explorer address bar, then create a `CORE` folder there.
3. Run `python -m core login` once, or just press **Sync now** in the panel. Your browser opens so you can sign in.

Your sign-in (`token.json`), the database and your settings stay in `%APPDATA%\CORE` and are never committed. Set `CORE_HOME` to use a different folder.

**Google permission:** CORE asks to read and edit your calendar *events* (needed for the **+ Event** and **Edit** buttons). If you updated from an older version, Google asks you to sign in once more.

## The control panel

Three tabs, plus a ☰ menu (Schedule check, Layout style) and a **Sync now** button. It also syncs by itself every 5 minutes (`--sync-minutes 0` turns that off).

**Home**
- **Next up:** your next event on a 60-dot ring that empties over the final hour (green, amber under 15 min, red under 5), with a smaller circle for the last 3 minutes. Shows the event's location and description.
- **Focus:** only what is happening *right now* (an event in progress, a task inside its own window, or the prep chores in Departure Mode).
- **Needing Input:** appears only when CORE has something to ask or a reminder needs you.
- **Tasks:** type a sentence in the prompt box (see below), search, select several, archive and restore. Archived tasks are deleted after 14 days.
- **Coming up:** upcoming events, with overlaps and too-close events flagged.

**Calendar:** month and week views like Google Calendar. Click a day to open its week; click an event for details (time, location with a Maps link, description, link to Google Calendar). **+ Event** adds one, **Edit** changes it, **Delete** removes it (with a confirmation). Changes go straight to Google Calendar. Tasks with due dates show as outlined chips. Sync covers the last 30 days and the next 90.

**Routines & bus:** daily routines (chores CORE adds each day), your home bus stop and the places you reach by bus, saved trip times, the walk buffer, and the optional Google Maps card.

The panel only listens on your own PC (127.0.0.1).

## Typing tasks

Type a normal sentence in the prompt box, like `I have to hand in my form before my 4pm class`, or use tags:

| Type | Means |
| --- | --- |
| `~15m`, `~1h`, `~1h30m`, or "half hour break" | how long it takes (CORE asks if you don't say) |
| `!leave` or `!door` | must be finished before you leave home |
| `@bus 14:30`, `@event 4pm` | a hard departure at that time |
| `#uni`, `#chore`, `#code`, `#hw` | category |
| `in 20m`, `in about 3 mins`, `tomorrow 9am`, `tmr`, `tonight`, `friday 8pm` | when it's due |
| `!high`, `!low` | priority |
| `!split` | spread steps over the time before the deadline (needs a due date 3+ days away) |

Dates are day/month/year (`4/12`, `4/12/26`, `tomorrow`, `friday`). A date with no time means 5 PM.

### Understanding sentences (local AI, optional)

A small model on your own PC (Ollama, `qwen2.5:3b`) works out the task, which calendar event you mean and where you're going. Setup: install Ollama from https://ollama.com, run `ollama pull qwen2.5:3b`, check with `python -m core ai`. The model unloads five minutes after you stop. Without Ollama, tags still work. Turn it off with `python -m core setting ai_enabled 0`.

CORE asks once how long a place takes (or looks it up with Google Maps, below), remembers it, adds the round trip to the task, and makes the event a departure.

## Departure Runway

Mark a departure (`@bus 14:30`, or `@bus` / `!anchor` in a calendar event title) and chores you must finish first (`!leave`). CORE works backward:

- **Door time** = departure minus your walk buffer (8 minutes unless changed).
- **Cutoff** = door time minus the minutes of unfinished `!leave` chores.
- Before the cutoff, Focus shows `RUNWAY: 24m left` and only tasks that fit. From the cutoff on it switches to `DEPARTURE MODE` showing only the `!leave` chores, shortest first, and turns red if they can't fit. See it with `python -m core now`.

## Bus timetable (BUSIT)

Waikato Regional Council publishes BUSIT's timetable as a public GTFS file. There is no public live-bus data, so times are the **scheduled** ones.

```powershell
python -m core bus update                 # download and load the timetable (about 2 MB)
python -m core bus stops "gate 1"         # find a stop number by name
python -m core bus next 2601 --route 21   # the next buses from a stop
python -m core bus home 14001147          # your home stop
python -m core bus dest work 14002124 --walk 10
```

(The **Routines & bus** tab does the stop setup with clicks.) After that, `@work 9am` finds the bus from your stop that gets you to the door by 9 and makes *that bus* the departure. CORE wants you at the stop 5 minutes early (`python -m core setting bus_stop_cushion_minutes 8`). Only direct buses are planned.

## Google Maps trip lengths (optional)

In **Routines & bus**, add your home address and a Google Maps API key (Routes API enabled; restrict the key to Routes API). Then CORE looks up bus trip times itself instead of asking. It asks for a typical weekday 8 AM trip, and falls back to the car time if Google knows no bus route. Only your home address and the place name are sent to Google, and only when a key is set. The key is kept in CORE's local database, not in the repo. Press **Test** to check it.

## Tray app (background mode)

`python -m core tray` runs CORE quietly so you don't need a window open:

- A **ring icon** that empties as the next event gets close; hover for the event, one task and when to leave.
- **Windows pop-up notifications** for reminders and Departure Runway alerts. After a sleep or restart you only get reminders from the last 30 minutes.
- Syncs every 5 minutes and serves the panel. Click the icon to open the panel; right-click for *Sync now*, *Mark top task done* and *Quit CORE*.

**"Time to leave" card.** When a departure is coming, a small always-on-top card appears at the top of the screen: "Leave in 10 min" with what's leaving (for example `Bus 3 leaves at 08:31`) and a live countdown, then "Time to go" at the door time. It never takes keyboard focus, goes away by itself, and each card shows once per departure. Preview it with `python -m core overlay`. Turn it off with `python -m core setting overlay_enabled 0` (you then get normal pop-ups).

Start it with Windows: `python -m core autostart on` (undo with `off`). If it doesn't start, see `tray.log` in `%APPDATA%\CORE`. After pulling, run `pip install -r desktop/requirements.txt` once.

## Reminder rules

Set at the top of `desktop/core/rules.py`:

- **Timed events:** 60 min, 15 min and at the start.
- **Deadlines** (title has due / assignment / exam / test / quiz / submit / deadline): 9 AM daily for the 7 days before, plus 2 h before if it has a time.
- **Other all-day events:** 8 PM the evening before.
- **Tasks:** "N days left" at 9 AM for the 3 days before, "Due today" at 9 AM, and a nudge 1 hour before. A step gets one reminder at 9 AM on its day.

## Command line

Everything in the panel can also be done in a terminal (from `desktop/`):

```powershell
python -m core login | sync | upcoming | next | check | watch
python -m core task add "Chemistry essay" --due 4/12/26 --split   # also: list, done, archive, delete
python -m core routine add "Feed cats" --time 07:30 --minutes 3 --blocker
python -m core capture "Feed cats ~3m !leave"
python -m core setting default_walk_buffer_minutes 10
```

`check` reports overlapping events and ones less than 15 minutes apart (`--gap 30` to change it).

## Tests

```bash
pip install pytest
python -m pytest tests
```
