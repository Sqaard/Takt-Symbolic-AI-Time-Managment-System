"""Portable scenarios; demo dates move with the user's Shanghai date."""
from datetime import datetime, timedelta
from .models import local_now


def demo_document(name="study", now=None):
    now = now or local_now()
    day = now.date() + timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)

    def at(offset, hour, minute=0):
        return datetime.combine(day + timedelta(days=offset), datetime.min.time()).replace(hour=hour, minute=minute).isoformat(timespec="minutes")

    settings = {"start_date": day.isoformat(), "horizon_days": 7, "work_start": "09:00",
                "work_end": "19:00", "weekdays": [0, 1, 2, 3, 4], "lunch_enabled": True,
                "lunch_start": "13:00", "lunch_end": "14:00", "break_min": 15,
                "daily_limit_min": 300, "auto_replan": True, "timezone": "Asia/Shanghai"}

    def task(tid, title, duration, priority=2, deps=None, deadline=None, mandatory=True, preference="any", earliest=None):
        return {"id": tid, "title": title, "duration_min": duration, "priority": priority,
                "dependencies": deps or [], "deadline": deadline, "earliest": earliest,
                "mandatory": mandatory, "preference": preference, "status": "todo", "notes": "", "pinned_start": None}

    if name == "study":
        tasks = [
            task("read", "Study Symbolic AI", 60, 3, deadline=at(0, 19), preference="morning"),
            task("model", "Define facts and rules", 90, 3, ["read"], at(1, 19), preference="morning"),
            task("code", "Build the prototype", 120, 3, ["model"], at(3, 19)),
            task("slides", "Prepare the presentation", 60, 2, ["code"], at(6, 19)),
            task("video", "Record the demo", 45, 2, ["slides"], at(6, 19)),
            task("english", "Practise English", 45, 1, deadline=at(6, 19), mandatory=False, preference="afternoon"),
        ]
        events = [{"id": "lecture", "title": "University classes", "start": at(0, 12), "end": at(0, 15)},
                  {"id": "meeting", "title": "Project meeting", "start": at(1, 15), "end": at(1, 16)},
                  {"id": "sport", "title": "Workout", "start": at(2, 17), "end": at(2, 18, 30)}]
    elif name == "overload":
        settings.update(horizon_days=1, work_end="12:00", lunch_enabled=False, daily_limit_min=180)
        tasks = [task("urgent", "Mandatory report", 120, 3, deadline=at(0, 12)),
                 task("exam", "Exam preparation", 120, 3, deadline=at(0, 12)),
                 task("extra", "Extra practice", 60, 1, deadline=at(0, 12), mandatory=False)]
        events = []
    elif name == "cycle":
        tasks = [task("a", "Write the report", 60, 3, ["b"], at(3, 19)),
                 task("b", "Prepare the results", 60, 2, ["a"], at(3, 19)),
                 task("free", "Review lecture notes", 45, 2, deadline=at(3, 19))]
        events = []
    elif name == "search":
        settings.update(horizon_days=1, work_end="12:00", lunch_enabled=False, break_min=0, daily_limit_min=180)
        tasks = [task("flex", "Long flexible task", 120, 3, deadline=at(0, 12)),
                 task("tight", "Task with an early deadline", 60, 1, deadline=at(0, 10))]
        events = []
    else:
        raise ValueError("Unknown demo scenario.")
    return {"schema_version": 1, "settings": settings, "tasks": tasks, "events": events}
