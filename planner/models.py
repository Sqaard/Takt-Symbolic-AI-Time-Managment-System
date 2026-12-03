"""Validated, explicit knowledge representation. All local times are Shanghai time."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import re
import unicodedata

SHANGHAI = timezone(timedelta(hours=8), "Asia/Shanghai")
# Backward-compatible name used by earlier modules; it now means local Shanghai time.
MOSCOW = SHANGHAI
SLOT = 15


class ValidationError(ValueError):
    pass


def local_now() -> datetime:
    return datetime.now(MOSCOW).replace(tzinfo=None, microsecond=0)


def moment(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(MOSCOW).replace(tzinfo=None)
        if parsed.second or parsed.microsecond:
            raise ValueError()
        return parsed
    except (ValueError, TypeError):
        raise ValidationError("Enter a valid date and time to the nearest minute.")


def text(value, name, maximum=120):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
        raise ValidationError(f"{name}: use 1 to {maximum} characters.")
    return value.strip()


def integer(value, name, low, high, step=1):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high or value % step:
        raise ValidationError(f"{name}: use an integer from {low} to {high}, in steps of {step}.")
    return value


def boolean(value, name):
    if not isinstance(value, bool):
        raise ValidationError(f"{name}: a boolean value is required.")
    return value


def clock_minutes(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
        raise ValidationError("Time must use the HH:MM format.")
    hours, minutes = map(int, value.split(":"))
    return hours * 60 + minutes


def activity_key(item):
    """An explicit symbolic group; otherwise the normalized task/event title."""
    value = item.get("activity_group") or item.get("title", "")
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def activity_gaps(tasks):
    """Same-title sessions default to different days. Explicit rules override
    the default; the strictest explicit value wins within an activity group.
    Zero explicitly permits multiple sessions on one calendar day.
    """
    explicit = {}
    for task in tasks:
        key = activity_key(task)
        value = task.get("min_gap_days")
        if value is not None:
            explicit[key] = max(explicit.get(key, 0), value)
    return {activity_key(task): explicit.get(activity_key(task), 1) for task in tasks}


def validate_settings(raw):
    if not isinstance(raw, dict):
        raise ValidationError("Settings must be an object.")
    try:
        start = date.fromisoformat(raw["start_date"])
    except (KeyError, ValueError, TypeError):
        raise ValidationError("Enter a planning start date.")
    if not 2000 <= start.year <= 2100:
        raise ValidationError("The start date must be between 2000 and 2100.")
    ws = raw.get("work_start", "09:00")
    we = raw.get("work_end", "19:00")
    a, b = clock_minutes(ws), clock_minutes(we)
    if a >= b or a % SLOT or b % SLOT:
        raise ValidationError("Working hours must start before they end and use 15-minute increments.")
    weekdays = raw.get("weekdays", [0, 1, 2, 3, 4])
    if not isinstance(weekdays, list) or not weekdays or any(type(x) is not int or x not in range(7) for x in weekdays):
        raise ValidationError("Select at least one working day.")
    lunch = boolean(raw.get("lunch_enabled", True), "Lunch break")
    ls, le = raw.get("lunch_start", "13:00"), raw.get("lunch_end", "14:00")
    la, lb = clock_minutes(ls), clock_minutes(le)
    if lunch and (la >= lb or la < a or lb > b or la % SLOT or lb % SLOT):
        raise ValidationError("Lunch must be within working hours and use 15-minute increments.")
    return {
        "start_date": start.isoformat(),
        "horizon_days": integer(raw.get("horizon_days", 7), "Planning horizon", 1, 31),
        "work_start": ws, "work_end": we, "weekdays": sorted(set(weekdays)),
        "lunch_enabled": lunch, "lunch_start": ls, "lunch_end": le,
        "break_min": integer(raw.get("break_min", 15), "Buffer", 0, 60, SLOT),
        "daily_limit_min": integer(raw.get("daily_limit_min", 300), "Daily workload", 15, 900, SLOT),
        "auto_replan": boolean(raw.get("auto_replan", True), "Automatic replanning"),
        "timezone": "Asia/Shanghai",
    }


def validate_task(raw):
    if not isinstance(raw, dict):
        raise ValidationError("A task must be an object.")
    task_id = text(raw.get("id"), "ID", 64)
    if not re.fullmatch(r"[A-Za-z0-9_-]+", task_id):
        raise ValidationError("The ID contains invalid characters.")
    deps = raw.get("dependencies", [])
    if not isinstance(deps, list) or any(not isinstance(x, str) for x in deps):
        raise ValidationError("Dependencies must be a list of task IDs.")
    status = raw.get("status", "todo")
    preference = raw.get("preference", "any")
    lifecycle = raw.get("lifecycle", "ready")
    if status not in ("todo", "done") or preference not in ("any", "morning", "afternoon") or lifecycle not in ("ready", "waiting", "deferred", "needs_clarification"):
        raise ValidationError("Unknown status or time preference.")
    result = {
        "id": task_id, "title": text(raw.get("title"), "Title"),
        "duration_min": integer(raw.get("duration_min", 60), "Duration", 15, 720, SLOT),
        "priority": integer(raw.get("priority", 2), "Priority", 1, 3),
        "mandatory": boolean(raw.get("mandatory", True), "Mandatory status"),
        "paused": boolean(raw.get("paused", False), "Paused scheduling"),
        "status": status, "preference": preference, "dependencies": list(dict.fromkeys(deps)),
        "lifecycle": lifecycle, "project_id": str(raw.get("project_id", ""))[:64],
        "next_action": str(raw.get("next_action", ""))[:240],
        "finish_condition": str(raw.get("finish_condition", ""))[:240],
        "earliest": None, "deadline": None, "pinned_start": None,
        "notes": str(raw.get("notes", ""))[:2000],
    }
    group = raw.get("activity_group", "")
    if not isinstance(group, str) or len(group.strip()) > 80:
        raise ValidationError("Activity group must be text with at most 80 characters.")
    result["activity_group"] = group.strip()
    result["min_gap_days"] = (None if raw.get("min_gap_days") is None else
                              integer(raw["min_gap_days"], "Minimum day distance", 0, 14))
    if raw.get("deadline_buffer_min"):
        result["deadline_buffer_min"] = integer(raw["deadline_buffer_min"], "Deadline reserve", 0, 720, SLOT)
    for field in ("earliest", "deadline", "pinned_start"):
        if raw.get(field):
            result[field] = moment(raw[field]).isoformat(timespec="minutes")
    if result["earliest"] and result["deadline"] and result["earliest"] >= result["deadline"]:
        raise ValidationError("The deadline must be later than the earliest start.")
    if result["pinned_start"] and moment(result["pinned_start"]).minute % SLOT:
        raise ValidationError("Pinned time must use 15-minute increments.")
    return result


def validate_event(raw):
    if not isinstance(raw, dict):
        raise ValidationError("An event must be an object.")
    a, b = moment(raw.get("start")), moment(raw.get("end"))
    if a >= b:
        raise ValidationError("The event must end after it starts.")
    return {"id": text(raw.get("id"), "ID", 64), "title": text(raw.get("title"), "Title"),
            "start": a.isoformat(timespec="minutes"), "end": b.isoformat(timespec="minutes")}


def validate_document(raw):
    from .habits import validate_habit
    from .task_graph import validate_board
    if not isinstance(raw, dict) or raw.get("schema_version") != 1:
        raise ValidationError("Expected a Takt backup with schema_version = 1.")
    tasks_raw, events_raw = raw.get("tasks", []), raw.get("events", [])
    if not isinstance(tasks_raw, list) or len(tasks_raw) > 100 or not isinstance(events_raw, list) or len(events_raw) > 300:
        raise ValidationError("Version 1 supports up to 100 tasks and 300 events.")
    tasks = [validate_task(t) for t in tasks_raw]
    events = [validate_event(e) for e in events_raw]
    ids = {t["id"] for t in tasks}
    if len(ids) != len(tasks) or len({e["id"] for e in events}) != len(events):
        raise ValidationError("Task IDs and event IDs must be unique.")
    if any(dep not in ids for t in tasks for dep in t["dependencies"]):
        raise ValidationError("A dependency refers to a task that does not exist.")
    habits_raw = raw.get("habits", [])
    if not isinstance(habits_raw, list) or len(habits_raw) > 20:
        raise ValidationError("Use up to 20 habits.")
    habits = [validate_habit(h) for h in habits_raw]
    if len({h["id"] for h in habits}) != len(habits):
        raise ValidationError("Habit IDs must be unique.")
    overrides = raw.get("habit_overrides", {})
    if not isinstance(overrides, dict) or len(overrides) > 3000:
        raise ValidationError("Invalid habit occurrence history.")
    clean_overrides = {}
    for tid, patch in overrides.items():
        if not isinstance(tid, str) or not tid.startswith("hr_") or not isinstance(patch, dict):
            raise ValidationError("Invalid habit occurrence override.")
        allowed = {k: v for k, v in patch.items() if k in ("status", "paused", "pinned_start", "duration_min")}
        checked = validate_task({"id": tid, "title": "Habit session", **allowed})
        clean_overrides[tid] = {k: checked[k] for k in allowed}
    inbox_raw = raw.get("inbox", [])
    if not isinstance(inbox_raw, list) or len(inbox_raw) > 500:
        raise ValidationError("Use up to 500 inbox items.")
    inbox = []
    for item in inbox_raw:
        if not isinstance(item, dict):
            raise ValidationError("Invalid inbox item.")
        inbox.append({"id": text(item.get("id"), "Inbox ID", 64),
                      "text": text(item.get("text"), "Inbox thought", 500),
                      "captured_at": text(item.get("captured_at", ""), "Capture time", 40),
                      "state": item.get("state", "open"), "notes": str(item.get("notes", ""))[:500]})
        if inbox[-1]["state"] not in ("open", "clarified", "archived"):
            raise ValidationError("Invalid inbox state.")
    if len({item["id"] for item in inbox}) != len(inbox):
        raise ValidationError("Inbox IDs must be unique.")
    highlights = raw.get("daily_highlights", {})
    if not isinstance(highlights, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in highlights.items()):
        raise ValidationError("Invalid daily highlights.")
    reviews = raw.get("reviews", [])
    if not isinstance(reviews, list) or len(reviews) > 500:
        raise ValidationError("Use up to 500 review records.")
    clean_reviews = []
    for review in reviews:
        if not isinstance(review, dict) or review.get("kind") not in ("daily", "weekly"):
            raise ValidationError("Invalid review record.")
        clean_reviews.append({"id": text(review.get("id"), "Review ID", 64), "kind": review["kind"],
                              "date": text(review.get("date"), "Review date", 20),
                              "notes": str(review.get("notes", ""))[:1000],
                              "completed_at": text(review.get("completed_at", ""), "Review time", 40)})
    return {"schema_version": 1, "settings": validate_settings(raw.get("settings", {})),
            "tasks": tasks, "events": events, "habits": habits, "habit_overrides": clean_overrides,
            "inbox": inbox, "daily_highlights": highlights, "reviews": clean_reviews,
            "gtd": validate_board(raw.get("gtd"), inbox)}
