# Takt

Takt is a personal planner that fits tasks and recurring habits around classes,
meetings, and other commitments. It uses explicit rules and search to build a
schedule and show why each block was placed.

**Introduction to AI · Assignment 1 · Pavliuk Ivan and Alexandra**

## Quick start

Requires Python 3.10 or newer. The local planner uses the Python standard library
and plain HTML, CSS, and JavaScript. Windows users can double-click `run.bat`
after cloning or extracting the project.

```sh
git clone https://github.com/Sqaard/Takt-Symbolic-AI-Time-Managment-System.git
cd Takt-Symbolic-AI-Time-Managment-System
python app.py --open
```

Open [Takt on localhost](http://127.0.0.1:8840/). On Windows, `py -3` can
replace `python`. The first launch loads a sample **Study week**. Choose **Use
this plan** to keep the examples or **Start empty** to begin with a blank plan.
Stop the server with Ctrl+C. If port 8840 is occupied, run
`python app.py --port 8841 --open`.

## Plan a week

| View | Try this |
| --- | --- |
| **My Calendar** | Add a class under **Events**. Create a 45-minute task named “Draft report outline” with a Friday deadline. Select **Build plan**, then open its block to inspect the constraints. |
| **Inbox** | In **Task Life Graph**, capture “Report for Friday” as a sticky note, then choose **Clarify** and answer the routing questions. Confirm an action and its duration to make it eligible for scheduling. |
| **Habits** | Use **Sleep routine** to protect 23:00–07:00, or **Gym routine** to request three sessions per week with at least one full day between them. |
| **Settings** | Set work hours, breaks, and daily workload. Connect Google Calendar, load a demo scenario, or export your plan. |

The schedule uses **Asia/Shanghai (UTC+8)** and a 15-minute grid. Mark a task
complete after doing it so that dependent work can use that completion.

## How the symbolic planner works

[Task Life Graph and the GTD workflow](docs/TASK_LIFE_GRAPH.md) describes the
board groups, symbolic routing, and the productivity rules behind them.

For optional DeepSeek-assisted clarification, set `DEEPSEEK_API_KEY` in the
server environment or start Takt with `python app.py --deepseek-key-file PATH`.
The file can contain a raw token or an `experimental_bearer_token` entry.
**Auto-clarify** sends the selected card's text to DeepSeek for extraction.
Review the resulting facts and use **Route card** to apply the GTD rules.
The local solver handles calendar placement. The public demo offers manual
clarification.

1. **Represent facts.** Tasks carry durations, deadlines, priorities, prerequisites
   and optional pins. Events reserve time. Habits expand into protected intervals
   or flexible weekly sessions.
2. **Infer constraints.** Forward chaining derives facts such as
   `Required(report)` when mandatory slides depend on the report. Rules also
   propagate blocked prerequisites and flag dependency cycles.
3. **Search for legal placements.** Depth-first search with backtracking enforces
   time windows, availability, buffers, workload limits and activity spacing.
   Branch-and-bound prunes candidates whose optimistic score cannot beat the
   best plan already found.
4. **Rank and explain the result.** The solver prioritizes mandatory goals, then
   priority points, retained blocks, time preferences, and earlier starts.
   **Why this plan** shows rule derivations, search attempts, and a greedy
   baseline.

Try **Settings → Search vs. greedy choice**. In a 09:00–12:00 window, the greedy
baseline starts the two-hour task first and misses the 10:00 deadline of the
one-hour task. Backtracking schedules the one-hour task at 09:00 and the
two-hour task at 10:00, fitting both.

Search has time and state limits. A **feasible** result satisfies all mandatory
goals, with optimality still open. **Infeasible** means the mandatory set is
proven to conflict. **Unknown** means the search stopped with a partial plan and
could not establish feasibility. [Symbolic model and solver](docs/SYMBOLIC_AI.md)

## Google Calendar and data

For optional live sync, install `requirements.txt` in your Python environment or
run `setup.bat` on Windows. In **Settings → Google Calendar**, connect your own
OAuth client and select your source calendars. Takt reads their commitments and
publishes its own blocks to a dedicated calendar. You can also export an
`.ics` file or download a JSON backup. [Google Calendar setup](docs/GOOGLE_CALENDAR.md)

The local SQLite database lives at `data/takt.sqlite3`. For a shared evaluation
instance, run `python app.py --port 8843 --public-demo`. This mode starts with a
temporary sample database, shares edits among demo visitors, and disables Google
Calendar.

## Development and tests

| Path | Contents |
| --- | --- |
| `app.py`, `web/` | Local HTTP API and browser interface |
| `planner/models.py`, `planner/logic.py` | Data schema, facts and inference rules |
| `planner/search.py`, `planner/habits.py` | Scheduling search and recurring sessions |
| `planner/storage.py`, `planner/google_calendar.py` | SQLite persistence and calendar integration |
| `tests/`, `docs/` | Test suite, demonstration scenarios and implementation notes |

```sh
python -m unittest discover -s tests -v
python package.py
```

The tests cover inference, scheduling constraints, search limits, persistence,
HTTP endpoints and calendar sync. The packaging command writes a submission ZIP
beside the project directory. [Demo walkthrough](docs/DEMO.md) · [Verification notes](docs/VERIFICATION.md)
