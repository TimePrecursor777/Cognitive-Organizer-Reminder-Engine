# CORE: Cognitive Organizer & Reminder Engine

A local-first assistant that reads your Google Calendar on your PC and reminds you before things happen, first in the terminal and later on a desk device (ESP32 + LED ring).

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
python -m core watch      # keeps running and prints reminders when due
```

CORE only asks for **read-only** access to your calendar. Your sign-in (`token.json`) and the event database stay in `%APPDATA%\CORE` and are never committed.

## Reminder rules

Defined at the top of `desktop/core/rules.py`, so you can change the numbers there:

- **Timed events:** 60 min, 15 min and right at the start.
- **Deadlines** (title contains due / assignment / exam / test / quiz / submit / deadline): 9 AM daily for the 7 days before, plus 2 h before if it has a time.
- **Other all-day events:** 8 PM the evening before.

## Tests

```bash
pip install pytest
python -m pytest tests
```
