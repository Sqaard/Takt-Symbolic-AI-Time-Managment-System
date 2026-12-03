"""Explicit DFS/backtracking + branch-and-bound over a finite calendar.

No neural models, external solver or hidden API. A state contains assignments,
occupied slots, daily workloads and a position in a topological task order.
An action places the next task in a legal interval, or leaves it unscheduled.
Search is anytime: a time/node limit returns the best valid partial plan, with
an honest status. Only exhaustive search can prove the optimum (15-minute grid).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import math
import time

from .logic import build_knowledge
from .models import SLOT, activity_gaps, activity_key, clock_minutes, local_now, moment

WEIGHTS = {1: 1, 2: 3, 3: 6}


@dataclass(frozen=True)
class Placement:
    start: int
    size: int
    day: int
    mask: int
    padded: int
    preference_cost: int
    retained: int

    @property
    def end(self):
        return self.start + self.size


def bit_interval(start, end, total):
    start, end = max(0, start), min(total, end)
    return ((1 << (end - start)) - 1) << start if end > start else 0


def solve(document, now=None, time_limit=2.0, node_limit=60000):
    began = time.perf_counter()
    now = now or local_now()
    settings, tasks = document["settings"], document["tasks"]
    origin = datetime.fromisoformat(settings["start_date"])
    horizon = settings["horizon_days"]
    total = horizon * 24 * 60 // SLOT
    buffer_slots = settings["break_min"] // SLOT
    daily_cap = settings["daily_limit_min"] // SLOT
    by_id = {t["id"]: t for t in tasks}
    groups = {t["id"]: activity_key(t) for t in tasks}
    gaps = activity_gaps(tasks)
    fixed_days = {}
    for event in document["events"]:
        key = activity_key(event)
        if key in gaps:
            fixed_days.setdefault(key, []).append((moment(event["start"]).date() - origin.date()).days)
    pending = [t for t in tasks if t["status"] != "done" and t.get("lifecycle", "ready") not in ("waiting", "deferred", "needs_clarification")]
    done = {t["id"] for t in tasks if t["status"] == "done"}
    required_goals = {t["id"] for t in pending if not t.get("paused") and (t["mandatory"] or t.get("pinned_start"))}
    work_start, work_end = (clock_minutes(settings[k]) // SLOT for k in ("work_start", "work_end"))
    allowed = 0
    for day in range(horizon):
        if (origin + timedelta(days=day)).weekday() in settings["weekdays"]:
            allowed |= bit_interval(day * 96 + work_start, day * 96 + work_end, total)
            if settings["lunch_enabled"]:
                a, b = (clock_minutes(settings[k]) // SLOT for k in ("lunch_start", "lunch_end"))
                allowed &= ~bit_interval(day * 96 + a, day * 96 + b, total)
    first_future = math.ceil((now - origin).total_seconds() / (60 * SLOT))
    allowed &= ~bit_interval(0, first_future, total)

    busy = 0
    for event in document["events"]:
        a = math.floor((moment(event["start"]) - origin).total_seconds() / (60 * SLOT)) - buffer_slots
        b = math.ceil((moment(event["end"]) - origin).total_seconds() / (60 * SLOT)) + buffer_slots
        busy |= bit_interval(a, b, total)
    available = allowed & ~busy
    future_mask = bit_interval(max(0, first_future), total, total)

    previous = {b["task_id"]: b for b in (document.get("plan") or {}).get("blocks", [])}
    domains, no_window = {}, {}
    for task in pending:
        tid, size = task["id"], task["duration_min"] // SLOT
        if task.get("paused"):
            domains[tid] = []
            no_window[tid] = "Scheduling is paused. Open the task, select Resume scheduling on save, and save it."
            continue
        lo, hi = 0, total
        if task.get("earliest"):
            lo = max(lo, math.ceil((moment(task["earliest"]) - origin).total_seconds() / (60 * SLOT)))
        if task.get("deadline"):
            hi = min(hi, math.floor((moment(task["deadline"]) - origin).total_seconds() / (60 * SLOT)))
        pin = None
        if task.get("pinned_start"):
            pin = int((moment(task["pinned_start"]) - origin).total_seconds() / (60 * SLOT))
        candidates = []
        spacing_rejections = 0
        task_available = available
        if task.get("source_habit"):
            habit_allowed = 0
            for day in range(horizon):
                if (origin + timedelta(days=day)).weekday() not in task["allowed_weekdays"]:
                    continue
                a, b = (clock_minutes(task[k]) // SLOT for k in ("window_start", "window_end"))
                habit_allowed |= bit_interval(day * 96 + a, day * 96 + b, total)
                if settings["lunch_enabled"]:
                    la, lb = (clock_minutes(settings[k]) // SLOT for k in ("lunch_start", "lunch_end"))
                    habit_allowed &= ~bit_interval(day * 96 + la, day * 96 + lb, total)
            task_available = habit_allowed & future_mask & ~busy
        if size <= daily_cap:
            starts = [pin] if pin is not None else range(max(0, lo), min(total, hi) - size + 1)
            for start in starts:
                if start < lo or start < 0 or start + size > hi or start + size > total:
                    continue
                day = start // 96
                if day != (start + size - 1) // 96:
                    continue
                mask = bit_interval(start, start + size, total)
                if mask & task_available != mask:
                    continue
                if any(abs(day - fixed) < gaps[groups[tid]] for fixed in fixed_days.get(groups[tid], [])):
                    spacing_rejections += 1
                    continue
                clock = start % 96
                pref = task["preference"]
                penalty = sum(1 for s in range(clock, clock + size)
                              if (pref == "morning" and s >= 13 * 4) or (pref == "afternoon" and s < 14 * 4))
                if task.get("deadline_buffer_min") and task.get("deadline"):
                    deadline_slot = math.floor((moment(task["deadline"]) - origin).total_seconds() / (60 * SLOT))
                    penalty += max(0, start + size + task["deadline_buffer_min"] // SLOT - deadline_slot)
                start_iso = (origin + timedelta(minutes=start * SLOT)).isoformat(timespec="minutes")
                end_iso = (origin + timedelta(minutes=(start + size) * SLOT)).isoformat(timespec="minutes")
                old = previous.get(tid, {})
                retained = int(old.get("start") == start_iso and old.get("end") == end_iso)
                candidates.append(Placement(start, size, day, mask,
                                            bit_interval(start - buffer_slots, start + size + buffer_slots, total),
                                            penalty, retained))
        candidates.sort(key=lambda p: (-p.retained, p.preference_cost, p.start))
        domains[tid] = candidates
        if not candidates:
            if spacing_rejections:
                reason = f'activity spacing requires at least {gaps[groups[tid]]} calendar day(s) between sessions, including fixed events. Change the interval, dates or horizon.'
            elif pin is not None:
                reason = "the pinned time conflicts with availability, working hours, the deadline, current time or the daily limit."
            elif size > daily_cap:
                reason = "the continuous duration exceeds the daily limit. Split the work into separate tasks or increase the limit."
            elif task.get("deadline") and moment(task["deadline"]) <= now:
                reason = "the deadline has passed. Update it or mark the task as done."
            else:
                reason = "no continuous free window fits the duration, earliest start and deadline in this planning period."
            no_window[tid] = reason

    # Pinning is a hard promise, even for a previously optional task.
    reasoning_tasks = [dict(t, mandatory=not t.get("paused") and (t["mandatory"] or bool(t.get("pinned_start")))) for t in tasks]
    kb, cycles = build_knowledge(reasoning_tasks, no_window)
    blocked = {f.subject for f in kb.facts if f.predicate == "Blocked"}
    required = {f.subject for f in kb.facts if f.predicate == "Required"}
    effective_priority = {t["id"]: t["priority"] for t in pending}
    for _ in range(len(pending)):
        changed = False
        for t in pending:
            for dep in t["dependencies"]:
                if dep in effective_priority and effective_priority[dep] < effective_priority[t["id"]]:
                    effective_priority[dep] = effective_priority[t["id"]]
                    changed = True
        if not changed:
            break

    # Topological ordering still allows independent tasks to be placed at ANY
    # time. It does not force chronological order of assignment decisions.
    ordered, unresolved = [], {t["id"] for t in pending if t["id"] not in blocked}
    visited = set(done) | blocked
    while unresolved:
        ready = [tid for tid in unresolved if all(dep in visited for dep in by_id[tid]["dependencies"])]
        if not ready:
            raise RuntimeError("Unclassified cycle in task graph")
        tid = min(ready, key=lambda x: (x not in required, not bool(by_id[x].get("pinned_start")),
                                       -effective_priority[x], by_id[x].get("deadline") or "9999", len(domains[x]), x))
        ordered.append(tid)
        unresolved.remove(tid)
        visited.add(tid)

    n = len(ordered)
    # Optimistic lexicographic upper bounds; impossible capacity is relaxed.
    suffix = [(0, 0, 0, 0, 0)] * (n + 1)
    for i in range(n - 1, -1, -1):
        tid, tail = ordered[i], suffix[i + 1]
        ds = domains[tid]
        suffix[i] = (tail[0] + int(tid in required_goals), tail[1] + WEIGHTS[by_id[tid]["priority"]],
                     tail[2] + max(p.retained for p in ds),
                     tail[3] - min(p.preference_cost for p in ds), tail[4] - min(p.start for p in ds))

    def add(a, b):
        return tuple(x + y for x, y in zip(a, b))

    def reward(tid, p):
        return (int(tid in required_goals), WEIGHTS[by_id[tid]["priority"]], p.retained, -p.preference_cost, -p.start)

    def legal(tid, p, assignments, occupied, loads):
        for dep in by_id[tid]["dependencies"]:
            if dep not in done and (dep not in assignments or assignments[dep].end > p.start):
                return "dependency"
        if p.mask & occupied:
            return "overlap"
        if loads[p.day] + p.size > daily_cap:
            return "daily_limit"
        for other, placed in assignments.items():
            if groups[tid] == groups[other] and abs(p.day - placed.day) < gaps[groups[tid]]:
                return "activity_spacing"
        return None

    # Reproducible, deliberately simple baseline: highest priority first,
    # first legal start. Dependencies are respected through a topological order.
    def greedy():
        assignment, occupied, loads = {}, 0, [0] * horizon
        baseline_order, remaining = [], set(ordered)
        while remaining:
            ready = [x for x in remaining if all(dep not in remaining for dep in by_id[x]["dependencies"])]
            tid = min(ready, key=lambda x: (-by_id[x]["priority"], by_id[x].get("deadline") or "9999", x))
            baseline_order.append(tid)
            remaining.remove(tid)
        score = (0, 0, 0, 0, 0)
        for tid in baseline_order:
            for p in sorted(domains[tid], key=lambda p: p.start):
                if legal(tid, p, assignment, occupied, loads) is None:
                    assignment[tid] = p
                    occupied |= p.padded
                    loads[p.day] += p.size
                    score = add(score, reward(tid, p))
                    break
        return assignment, score

    best, best_score = greedy()
    baseline = {"scheduled": len(best), "mandatory_scheduled": best_score[0], "priority_points": best_score[1]}
    stats = {"nodes": 0, "bound_prunes": 0, "rejected": {"dependency": 0, "overlap": 0, "daily_limit": 0, "activity_spacing": 0}, "backtracks": 0}
    trace, assignment, loads = [], {}, [0] * horizon
    limited = False

    def log(kind, tid, message):
        if len(trace) < 70:
            trace.append({"kind": kind, "task_id": tid, "message": message})

    def dfs(index, occupied, score):
        nonlocal best, best_score, limited
        if stats["nodes"] >= node_limit or time.perf_counter() - began >= time_limit:
            limited = True
            return
        stats["nodes"] += 1
        if score > best_score:
            best, best_score = dict(assignment), score
        if index == n:
            return
        if add(score, suffix[index]) <= best_score:
            stats["bound_prunes"] += 1
            return
        tid = ordered[index]
        for p in domains[tid]:
            rejected = legal(tid, p, assignment, occupied, loads)
            if rejected:
                stats["rejected"][rejected] += 1
                log("reject", tid, {"dependency": "The prerequisite is not scheduled or finishes after this window starts.",
                                    "overlap": "This window overlaps another task or its buffer.",
                                    "daily_limit": "This would exceed the daily workload limit.",
                                    "activity_spacing": "Another session in this activity group is too close; the minimum day distance is a hard constraint."}[rejected])
                continue
            assignment[tid] = p
            loads[p.day] += p.size
            log("try", tid, f'Trying {(origin + timedelta(minutes=p.start * SLOT)).strftime("%d.%m %H:%M")}.')
            dfs(index + 1, occupied | p.padded, add(score, reward(tid, p)))
            loads[p.day] -= p.size
            del assignment[tid]
            stats["backtracks"] += 1
            if limited:
                return
        # Skipping preserves a valid partial plan; it NEVER marks a task done.
        dfs(index + 1, occupied, score)

    dfs(0, 0, (0, 0, 0, 0, 0))
    mandatory_ok = required_goals <= best.keys()
    logically_impossible = bool(required_goals & blocked)
    if mandatory_ok:
        status = "feasible" if limited else "optimal"
    else:
        status = "infeasible" if not limited or logically_impossible else "unknown"

    blocks = []
    for tid, p in sorted(best.items(), key=lambda item: (item[1].start, item[0])):
        task = by_id[tid]
        reasons = ["A continuous block of the required duration; working hours and the deadline are respected.",
                   "No overlaps with events or other tasks; the required buffer is respected."]
        if task["dependencies"]:
            reasons.append("Prerequisites are complete or scheduled earlier: " + ", ".join(by_id[d]["title"] for d in task["dependencies"]) + ".")
        if tid in required and not task["mandatory"]:
            reasons.append("Required as a prerequisite for a mandatory task.")
        if p.retained:
            reasons.append("The time from the previous plan was retained.")
        if task.get("pinned_start"):
            reasons.append("The time was pinned by the user.")
        if task["preference"] != "any":
            clock = p.start % 96
            preference_met = clock + p.size <= 13 * 4 if task["preference"] == "morning" else clock >= 14 * 4
            reasons.append("The time-of-day preference is satisfied." if preference_met else
                           "The time-of-day preference is only partly satisfied or yielded to other objectives.")
        if task.get("deadline_buffer_min") and task.get("deadline"):
            finish = origin + timedelta(minutes=p.end * SLOT)
            reserve = int((moment(task["deadline"]) - finish).total_seconds() / 60)
            reasons.append(f"Deadline reserve: {reserve} min available, {task['deadline_buffer_min']} min preferred.")
        key = groups[tid]
        peers = [other for other in best if other != tid and groups[other] == key]
        if gaps[key] and (peers or fixed_days.get(key)):
            reasons.append(f'Activity spacing: at least {gaps[key]} calendar day(s) between “{task.get("activity_group") or task["title"]}” sessions, including matching fixed events.')
        blocks.append({"task_id": tid, "title": task["title"], "priority": task["priority"],
                       "start": (origin + timedelta(minutes=p.start * SLOT)).isoformat(timespec="minutes"),
                       "end": (origin + timedelta(minutes=p.end * SLOT)).isoformat(timespec="minutes"),
                       "duration_min": task["duration_min"], "pinned": bool(task.get("pinned_start")), "reasons": reasons})
        if task.get("source_habit"):
            blocks[-1]["source_habit"] = task["source_habit"]
            blocks[-1]["reasons"].append("A recurring habit session, placed within its own allowed days and time window.")

    unscheduled = []
    for task in pending:
        tid = task["id"]
        if tid in best:
            continue
        if tid in cycles:
            code, reason = "cycle", "Dependency cycle. Remove one of the dependencies in the cycle."
        elif tid in no_window:
            code, reason = "no_window", no_window[tid]
        elif tid in blocked:
            code, reason = "blocked_dependency", "A prerequisite is blocked; see the inference chain."
        elif any(d not in done and d not in best for d in task["dependencies"]):
            code, reason = "dependency", "A prerequisite is not included in the current plan."
        elif not limited and any(other in best and groups[tid] == groups[other] for other in by_id if other != tid) and all(
                any(groups[tid] == groups[other] and abs(p.day - placed.day) < gaps[groups[tid]]
                    for other, placed in best.items()) for p in domains[tid]):
            code, reason = "activity_spacing", f'No slot in the selected plan respects the {gaps[groups[tid]]}-day activity spacing rule. Extend the horizon or change Minimum day distance. This is a conflict with the selected plan, not proof that this task can never fit.'
        else:
            code = "search_limit" if limited else "selection"
            reason = ("Not included in the best plan found before the search limit. This does not prove that scheduling it is impossible." if limited else
                      "Not selected under the current priorities and constraints. Free up time, extend the horizon or change mandatory status.")
        unscheduled.append({"task_id": tid, "title": task["title"], "mandatory": tid in required_goals, "code": code, "reason": reason})

    free_by_day = [min(daily_cap, (available & bit_interval(d * 96, (d + 1) * 96, total)).bit_count()) * SLOT for d in range(horizon)]
    capacity = sum(free_by_day)
    needed = sum(t["duration_min"] for t in pending if t["id"] in required)
    warnings = []
    conflicts = []
    window_end = origin + timedelta(days=horizon)
    fixed = [(event, moment(event["start"]), moment(event["end"])) for event in document["events"]
             if moment(event["start"]) < window_end and moment(event["end"]) > max(origin, now)]
    for i, (a, sa, ea) in enumerate(fixed):
        for b, sb, eb in fixed[i + 1:]:
            if sa < eb and sb < ea and a["id"] != b["id"]:
                conflicts.append({"first": a["title"], "second": b["title"],
                                  "start": max(sa, sb).isoformat(timespec="minutes"),
                                  "end": min(ea, eb).isoformat(timespec="minutes")})
    if conflicts:
        examples = "; ".join(f'{c["first"]} / {c["second"]} at {c["start"].replace("T", " ")}' for c in conflicts[:3])
        warnings.append("Fixed commitments overlap: " + examples + ". Edit a source event or routine to resolve this; new tasks avoid both commitments.")
    if needed > capacity:
        warnings.append(f"Mandatory tasks and their prerequisites need {needed} min; at most {capacity} min are available. At least {needed - capacity} min are missing.")
    if not mandatory_ok:
        warnings.append("A valid partial schedule is shown. Not all mandatory tasks are scheduled.")
    if limited and not mandatory_ok:
        warnings.append("Search limit reached. Optimality is not proven; a missing complete plan does not imply impossibility unless a separate conflict has been proven.")
    stats.update(elapsed_ms=round((time.perf_counter() - began) * 1000), limit_reached=limited,
                 node_limit=node_limit, time_limit_seconds=time_limit)
    return {
        "source_revision": document.get("revision", 0), "generated_at": now.isoformat(timespec="seconds"),
        "status": status, "optimality_proven": not limited, "mandatory_feasible": mandatory_ok,
        "blocks": blocks, "unscheduled": unscheduled, "warnings": warnings, "stats": stats,
        "fixed_conflicts": conflicts[:30],
        "summary": {"scheduled": len(blocks), "pending": len(pending), "completed": len(done),
                    "mandatory_scheduled": len(required_goals & best.keys()), "mandatory_total": len(required_goals),
                    "planned_minutes": sum(b["duration_min"] for b in blocks), "capacity_minutes": capacity,
                    "priority_points": best_score[1], "retained": best_score[2]},
        "baseline": baseline, "trace": trace,
        "activity_rules": [{"group": key, "min_gap_days": gap,
                            "task_ids": [tid for tid in groups if groups[tid] == key]}
                           for key, gap in sorted(gaps.items())
                           if sum(value == key for value in groups.values()) > 1 or fixed_days.get(key)],
        "knowledge": {"facts": [str(f) for f in sorted(kb.facts)], "derivations": kb.derivations,
                      "rules_count": len(kb.rules), "search_order": ordered},
    }
