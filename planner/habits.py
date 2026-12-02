"""Expand human habits into fixed commitments and symbolic session goals.

Fixed habits repeat at a chosen local time, including overnight sleep.
Flexible habits have a weekly target, allowed weekdays and a daily window.
Occurrence IDs stay stable within an ISO week across planning horizons.
"""
from __future__ import annotations
from datetime import datetime, timedelta
import math
import re

from .models import ValidationError, boolean, clock_minutes, integer, text, validate_task


def validate_habit(raw):
    if not isinstance(raw, dict):
        raise ValidationError("A habit must be an object.")
    hid = text(raw.get("id"), "Habit ID", 40)
    if not re.fullmatch(r"[A-Za-z0-9_-]+", hid):
        raise ValidationError("Invalid habit ID.")
    kind = raw.get("kind", "flexible")
    if kind not in ("fixed", "flexible"):
        raise ValidationError("Choose a fixed routine or flexible habit.")
    days = raw.get("weekdays", list(range(7)))
    if not isinstance(days, list) or not days or any(type(d) is not int or d not in range(7) for d in days):
        raise ValidationError("Select at least one weekday for this habit.")
    start, end = raw.get("window_start", "09:00"), raw.get("window_end", "21:00")
    fixed = raw.get("time", "23:00")
    if clock_minutes(fixed) % 15 or clock_minutes(start) % 15 or clock_minutes(end) % 15:
        raise ValidationError("Habit times must use 15-minute increments.")
    if kind == "flexible" and clock_minutes(start) >= clock_minutes(end):
        raise ValidationError("The habit window must end after it starts.")
    return {"id": hid, "title": text(raw.get("title"), "Habit name"), "kind": kind,
            "enabled": boolean(raw.get("enabled", True), "Enabled habit"),
            "duration_min": integer(raw.get("duration_min", 60), "Duration", 15, 720, 15),
            "weekdays": sorted(set(days)), "time": fixed,
            "window_start": start, "window_end": end,
            "sessions_per_week": integer(raw.get("sessions_per_week", 3), "Sessions per week", 1, 7),
            "min_gap_days": integer(raw.get("min_gap_days", 1), "Minimum day distance", 0, 14),
            "priority": integer(raw.get("priority", 2), "Priority", 1, 3),
            "mandatory": boolean(raw.get("mandatory", True), "Mandatory habit"),
            "activity_group": text(raw.get("activity_group") or raw.get("title"), "Activity group", 80)}


def expand_habits(document):
    settings = document["settings"]
    first = datetime.fromisoformat(settings["start_date"])
    last = first + timedelta(days=settings["horizon_days"])
    events, tasks = [], []
    overrides = document.get("habit_overrides", {})
    for habit in document.get("habits", []):
        if not habit["enabled"]:
            continue
        if habit["kind"] == "fixed":
            # Include yesterday's routine if it crosses into the first day.
            for offset in range(-1, settings["horizon_days"]):
                day = first + timedelta(days=offset)
                if day.weekday() not in habit["weekdays"]:
                    continue
                start = day + timedelta(minutes=clock_minutes(habit["time"]))
                end = start + timedelta(minutes=habit["duration_min"])
                if end <= first or start >= last:
                    continue
                events.append({"id": f'habit-fixed-{habit["id"]}-{day:%Y%m%d}', "title": habit["title"],
                               "start": start.isoformat(timespec="minutes"), "end": end.isoformat(timespec="minutes"),
                               "source": "habit", "habit_id": habit["id"], "activity_group": habit["activity_group"]})
            continue
        monday = first - timedelta(days=first.weekday())
        while monday < last:
            end_week = monday + timedelta(days=7)
            days = [monday + timedelta(days=i) for i in range(7)
                    if first <= monday + timedelta(days=i) < last and i in habit["weekdays"]]
            if days:
                # Targets refer to calendar weeks (Mon–Sun), prorated at edges.
                full_days = len(habit["weekdays"])
                target = min(len(days), math.ceil(habit["sessions_per_week"] * len(days) / full_days))
                full_target = min(habit["sessions_per_week"], full_days)
                completed = [i for i in range(full_target)
                             if overrides.get(f'hr_{habit["id"]}_{monday:%Y%m%d}_{i}', {}).get("status") == "done"]
                # Completed sessions keep their IDs and weekly credit even when
                # a later view starts after their original date.
                remaining = min(target, full_target - len(completed))
                indices = completed + [i for i in range(full_target) if i not in completed][:remaining]
                for index in sorted(indices):
                    tid = f'hr_{habit["id"]}_{monday:%Y%m%d}_{index}'
                    raw = {"id": tid, "title": habit["title"], "duration_min": habit["duration_min"],
                           "priority": habit["priority"], "mandatory": habit["mandatory"], "status": "todo",
                           "dependencies": [], "earliest": max(first, monday).isoformat(timespec="minutes"),
                           "deadline": min(last, end_week).isoformat(timespec="minutes"), "preference": "any",
                           "activity_group": habit["activity_group"], "min_gap_days": habit["min_gap_days"]}
                    raw.update(overrides.get(tid, {}))
                    task = validate_task(raw)
                    task.update(source_habit=habit["id"], allowed_weekdays=habit["weekdays"],
                                window_start=habit["window_start"], window_end=habit["window_end"])
                    tasks.append(task)
            monday = end_week
    return tasks, events


def planning_document(document):
    import copy
    model = copy.deepcopy(document)
    tasks, events = expand_habits(document)
    model["tasks"] += tasks
    model["events"] += ([] if document.get("demo_name") else document.get("google_events", [])) + events
    return model
