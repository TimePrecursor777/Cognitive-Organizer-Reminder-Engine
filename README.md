# CORE: Cognitive Organizer & Reminder Engine

A local-first assistant that reads your Google Calendar on your PC and reminds you before things happen, first in the terminal and later on a desk device (ESP32 + LED ring).

## Easy start (Windows)

Double-click **`Start CORE.bat`** in the project folder. It finds your `.venv-core` Python, installs the packages the first time, and opens the control panel in your browser. Close its window to stop CORE. For a desktop icon: right-click `Start CORE.bat` > Show more options > Send to > Desktop (create shortcut).

Running `python -m core` with no command does the same as `python -m core panel`.

## Plan

1. **Desktop program (this folder: `desktop/`).** Syncs Google Calendar into a local database and turns events into reminders using simple rules.
2. **Desk device.** ESP32 firmware that shows the next event as a countdown on an LED ring, with a button to mark it done or snooze it.
3. **Join them up.** Button presses sync back to the PC, you can add tasks that aren't on the calendar, and it runs in the background.
4. **Later: local AI.** A small model running in Ollama on top of the rules.

## Run step 1 on Windows

1. Install Python 3.12+ from python.org (tick "Add Python to PATH").
2. Put your Google OAuth `credentials.json` in `%APPDATA%\CORE\`.
   (Paste `%APPDATA%` into the File Explorer address bar, then create a `CORE` folder there.)
3. In a terminal, from the repo folder:

```powershell
cd desktop
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m core login      # opens your browser once to sign in
python -m core sync       # downloads the next 14 days
python -m core upcoming   # lists reminders it will give you
python -m core next       # next event + ring countdown preview
python -m core check      # finds overlapping events and ones too close together
python -m core panel      # opens the control panel in your browser
python -m core tray       # runs in the background: tray icon + pop-up reminders
python -m core autostart on   # start the tray app when Windows starts (off / status too)
python -m core task list  # your tasks (also: task add, done, archive, delete)
python -m core watch      # keeps running and prints reminders when due
```

CORE only asks for **read-only** access to your calendar. Your sign-in (`token.json`) and the event database stay in `%APPDATA%\CORE` and are never committed.

## Reminder rules

Defined at the top of `desktop/core/rules.py`, so you can change the numbers there:

- **Timed events:** 60 min, 15 min and right at the start.
- **Deadlines** (title contains due / assignment / exam / test / quiz / submit / deadline): 9 AM daily for the 7 days before, plus 2 h before if it has a time.
- **Other all-day events:** 8 PM the evening before.

## Tray app (background mode)

`python -m core tray` runs CORE quietly by the clock, so you don't need a terminal open:

- A **ring icon** that empties as your next event gets close (green, then amber, then red). Hover for the event name.
- **Windows pop-up notifications** for each reminder, for calendar events and for tasks. After a sleep or restart you only get reminders from the last 30 minutes, not a flood of old ones.
- Syncs your calendar every 5 minutes and serves the control panel. **Click the icon** to open the panel, or right-click for *Sync now* and *Quit CORE*.

To start it automatically when you sign in to Windows, run `python -m core autostart on`. Undo it with `autostart off`. If it ever doesn't start, look for `tray.log` in `%APPDATA%\CORE`.

After pulling this version, re-run `pip install -r requirements.txt` once to get the two new packages.

## Tasks

Tasks are things to do that aren't on your calendar: chores, assignments, study. Add them in the panel's **Tasks** card, or from the terminal:

```powershell
python -m core task add "Buy bin bags"
python -m core task add "Chemistry essay" --due 4/12/26 --split
python -m core task list
python -m core task done 3
python -m core task archive 3
python -m core task delete 3
```

- **Dates are day/month/year.** All of these work: `4/12`, `4/12/26`, `04/12/2026`, `tomorrow`, `friday` (the next Friday) and `2026-12-04`. With no year it means the next 4 December, and a two-digit year like `26` means 2026. A date with no time means **5 PM**; add a time like `--due "4/12 14:30"` for a specific time (the panel has a time box too). Impossible dates like `31/02` or a year that's far off (`5/12/2099`) are refused with a message.
- **Split into steps** spreads steps over the time before the deadline. Essays, reports and assignments get read-the-brief, research, draft and edit steps; exams and tests get topic list, study, practice and review steps; anything else gets start, halfway and finish. It needs a due date at least 3 days away. This is where a local AI model can help later.
- The panel groups tasks into **Overdue, Today, Upcoming and Someday**, so you can see what to do first. Years are shown on dates that aren't in the current year.
- **Ticking a task marks it done but keeps it**: it moves to a **Done** section, struck through, and you can untick it to bring it back. Ticking a task with steps marks its steps done too.
- **Select** (top right of the Tasks card) lets you tick several tasks and then **Mark done**, **Archive**, **Restore** or **Delete** them together. Archived tasks are hidden behind *Show archived*, and **Restore** brings them back. Delete asks you to click twice.
- The **calendar button** next to the due-date box lets you click a date instead of typing it.
- Reminders: a task gets "N days left" at 9 AM for the 3 days before, "Due today" at 9 AM, and a nudge 1 hour before. A step gets one reminder at 9 AM on its day. `python -m core watch` prints these.

## Control panel

`python -m core panel` opens a page in your browser at `http://127.0.0.1:8765`. It has two tabs, **Home** (below) and **Calendar** (a month and week view of your synced events, with tasks that have due dates shown as outlined chips; click a day to see its week). Calendar sync now covers the last 30 days and the next 90.

Home has:

- **Next up:** your next event on a ring that matches the LED ring you'll have on your desk. It empties during the final hour and turns amber, then red.
- **Reminders needing you:** reminders that have fired for events that haven't finished. Press **Done** to clear one, which is what a physical button will do later.
- **Schedule check:** overlaps and events that are too close, with the minimum gap adjustable on the page.
- **Coming up:** your upcoming events, with problems flagged.
- **Sync now** button, plus an automatic sync every 5 minutes (`--sync-minutes 0` turns it off).

It only listens on your own PC (127.0.0.1), and nothing outside this computer can reach it. Stop it with Ctrl+C in the terminal. The same server is what the ESP32 desk device will talk to later.

## Schedule check

`python -m core check` looks at your synced events and reports:

- **OVERLAP:** two events that run at the same time, and for how long.
- **TOO CLOSE:** events with less than 15 minutes between them. Use `python -m core check --gap 30` to change the minimum.

All-day events are ignored. Run `sync` first so it checks your latest calendar. The rules live in `desktop/core/schedule.py`.

## Tests

```bash
pip install pytest
python -m pytest tests
```

## Task details, routines and settings

Tasks can now carry the details the departure planner needs:

    python -m core task add "Feed cats" --minutes 3 --blocker --location home_only --category chore

`--blocker` means "must be finished before I leave home". `--priority 1|2|3` (1 = high), `--anchor` marks a hard departure such as a bus.

Daily routines create their task each day once their time has passed:

    python -m core routine add "Feed cats" --time 07:30 --minutes 3 --blocker
    python -m core routine list
    python -m core routine add "Uni bag" --time 07:00 --weekdays 0,1,2,3,4

Settings (the walk buffer is 8 minutes unless you change it):

    python -m core setting default_walk_buffer_minutes 10

## Quick capture

One typed line becomes a task, from the terminal (`python -m core capture ...`) or the box at the top of the Tasks card in the panel:

| Type | Means |
| --- | --- |
| `~15m`, `~1h`, `~1h30m` | how long it takes (default 5 minutes) |
| `!leave` or `!door` | must be finished before you leave home (home-only) |
| `@bus 14:30`, `@event 4pm` | a hard departure at that time (tomorrow if it has passed) |
| `#uni`, `#chore`, `#code`, `#hw` | category |
| `in 20m`, `tomorrow 9am`, `tmr`, `tonight`, `at midnight`, `friday 8pm`, `on monday` | when it's due |
| `!high`, `!low` | priority |

Example: `Feed cats ~3m !leave #chore`.

## Departure Runway

Add a departure (an "anchor") like `@bus 14:30`, or put `@bus` / `!anchor` in a calendar event's title. Mark chores you must finish before leaving with `!leave`. CORE then works backward:

- **Door time** = departure minus your walk buffer (8 minutes unless changed).
- **Cutoff** = door time minus the minutes of unfinished `!leave` chores.
- Before the cutoff, the **Focus** card shows `RUNWAY: 24m left` and only tasks that fit in the time left.
- From the cutoff on, it switches to `DEPARTURE MODE` and shows only the `!leave` chores, shortest first. If they can't all fit before the door, it turns red: `⚠ 8m of prep left | Door in 5m`.

See it in the panel's Focus card, or run `python -m core now`.

## Type it the way you'd say it (local AI)

You can type a normal sentence, like `I have to deliver metal before my 4pm appointment`, in the panel's capture box. A small model running on your own PC (through Ollama) works out the task, which calendar event you mean and where you're going. CORE then does the maths: it asks once how far the place is (and remembers), adds the round trip to the task, makes the event a departure, and the Focus card counts back so you leave earlier.

Setup (once):
1. Install Ollama from https://ollama.com.
2. In a terminal: `ollama pull qwen3:8b` (about 5 GB). It's the same model the Buster voice assistant uses, so the two share one copy on your graphics card.
3. Check with `python -m core ai`.

The model is unloaded from your graphics card 30 minutes after the last use (the same as Buster), and loaded in the background when you click the capture box. If that's too long while gaming, shorten it with `python -m core setting ai_keep_alive 5m`, or use the lighter `qwen2.5:3b`. Without Ollama, sentences are saved as plain tasks and tags (`~3m !leave @bus 14:30`) still work. Turn it off with `python -m core setting ai_enabled 0`; change the model with `python -m core setting ai_model <name>`; change how long it stays loaded with `python -m core setting ai_keep_alive 2m`.

## Bus timetable (BUSIT)

Waikato Regional Council publishes BUSIT's timetable as a public GTFS file. It has no public live-bus data (as of July 2026), so times here are the **scheduled** ones.

    python -m core bus update                        # download and load the timetable (about 2 MB)
    python -m core bus stops "gate 1"                # find a stop number by name
    python -m core bus next 2601 --route 21          # the next buses from a stop
    python -m core bus plan 2601 --to 8494 --arrive-by 9:00

`bus plan` finds the latest single bus that still gets you there by the time you give. Changes between buses aren't planned yet. If you downloaded the zip yourself, run `python -m core bus update path\to\busit-nz-public.zip`. Times are read as New Zealand time, so run it on a PC set to NZ time.

### "Be at Wintec by 9": bus-aware departures

Tell CORE once which stop is yours and where you get off (stop numbers come from `bus stops`):

    python -m core bus home 14001147
    python -m core bus dest wintec 14002124 --walk 10

Then `@wintec 9am` (or `Class @wintec 9am`) finds the bus from your stop that gets you to the door by 9, and makes *that bus* the departure. CORE wants you standing at the stop a few minutes early so you don't miss it (5 minutes unless you change it: `python -m core setting bus_stop_cushion_minutes 8`). The Runway counts back from that: the walk to the stop (your walk buffer), then your `!leave` chores. If no direct bus fits, it keeps the time you typed and says so.

## Adding and editing events

In the Calendar tab, press **+ Event** to add one, or click an event and press **Edit**. Changes are saved straight to your Google Calendar. This needs write permission, so the first time you save (or sync) after updating, Google asks you to sign in again once; click through and it remembers.

## Routines & bus tab

The third tab lets you manage daily routines (chores CORE adds each day), your home bus stop and places you reach by bus (the `@work 9am` trick), saved trip times for places, and settings such as the walk buffer. Everything here can still be done from the command line too.

## Google Maps trip lengths (optional)

In the Routines & bus tab, add your home address and a Google Maps API key (Routes API). Then when you type something like "drop the form at the gym", CORE looks up the bus trip itself instead of asking you. Only your home address and the place name are sent to Google, and only when a key is set. The key is kept in CORE's local database, not in the repo.
