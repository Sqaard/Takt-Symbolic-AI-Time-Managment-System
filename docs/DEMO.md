# A 3–5-minute demonstration

Run `python app.py --open`. Scenarios in **My rules** replace current data;
download a JSON backup first if it contains personal tasks.

## 0:00–0:40 — Problem and input

Load **Study week**. Show fixed classes and the chain:
study -> define rules -> build -> prepare slides -> record the demo.
Open a task to show duration, deadline and prerequisites.
Explain: “I provide facts and constraints. The program searches for an
arrangement of tasks in time.”

## 0:40–1:30 — Replanning

Select a block, read its conditions and pin it. Add a meeting overlapping a
different, unpinned task. Show the affected task moving while the pinned
block stays, provided the constraints remain compatible. Completion must be
explicit; an elapsed block does not mark work done.

## 1:30–2:30 — Search versus greedy choice

Load **Search vs. greedy choice**. B occupies 09:00–10:00 and A 10:00–12:00.
In **How the AI reasons**, compare the baseline (one mandatory task) with
search (two). Explain state, action, constraint checks, backtracking and
optimistic-bound pruning. No neural model is called.

## 2:30–3:30 — Rules and conflicts

Load **Dependency cycle**. Show `CycleMember`, inferred `Blocked` facts and
the independent scheduled task. Alternatively, load **Not enough time** and
explain the difference between the full mandatory plan and a valid subset.

## 3:30–4:30 — Implementation and limitations

Show `planner/logic.py` and `planner/search.py`, then run:

```console
python -m unittest discover -s tests -v
```

Mention the 15-minute grid, continuous blocks, Shanghai time, estimated
durations and search limits. Show the Google Calendar connection screen and explain that the live OAuth
integration requires a personal Google client. `.ics` remains an offline option.

## Suggested six slides

1. Personal planning problem and outcome.
2. Knowledge representation: tasks, facts and dependency graph.
3. Production rules and a forward-chaining example.
4. States, DFS, backtracking and branch-and-bound.
5. Scenario results versus the baseline.
6. Limitations, verification and future Calendar integration.

Slides and video are separate student deliverables. This application and
guide provide material for preparing them.
