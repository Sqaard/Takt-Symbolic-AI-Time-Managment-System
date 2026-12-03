"""Symbolic inbox routing. The calendar solver consumes only confirmed actions."""
from datetime import date, timedelta
from uuid import uuid4

from .models import SLOT, ValidationError, boolean, integer, local_now, moment, text

GROUPS = ("inbox", "next", "projects", "waiting", "someday", "reference",
          "batch", "calendar", "tickler", "done", "trash")
DEFAULTS = {"wip_limit": 3, "next_limit": 2, "batch_min": 30, "review_days": 7}
RULES = {
    "clarify": "The card is captured. Decide what it means before scheduling it.",
    "fast": "GTD: an action under two minutes can be done during processing.",
    "delegate": "GTD: another person owns the next action. Track the result in Waiting for.",
    "project": "GTD: the desired outcome requires more than one action. Define its next action.",
    "next": "GTD: this is a confirmed action you can do. It is eligible for calendar planning.",
    "someday": "GTD: keep the idea and revisit it on its review date.",
    "reference": "GTD: keep useful information for retrieval.",
    "trash": "GTD: this item requires no action and has no reference value.",
    "date": "GTD: this belongs on a specific date. A timed commitment reserves its interval.",
    "tickler": "GTD: resurface this item when its review date arrives.",
    "batch": "Jedi Techniques: small, compatible, non-urgent actions can share one bounded block.",
}


def empty_board():
    return {"cards": {}, "settings": dict(DEFAULTS), "active": [], "focus": ""}


def validate_board(raw, inbox):
    board = empty_board()
    if not raw:
        return board
    if not isinstance(raw, dict) or not isinstance(raw.get("cards", {}), dict):
        raise ValidationError("Invalid Task Life Graph.")
    settings = raw.get("settings", {})
    if not isinstance(settings, dict):
        raise ValidationError("Invalid board settings.")
    for key, limits in {"wip_limit": (1, 20), "next_limit": (1, 12), "batch_min": (15, 120, SLOT),
                        "review_days": (1, 365)}.items():
        board["settings"][key] = integer(settings.get(key, DEFAULTS[key]), key.replace("_", " "), *limits)
    ids = {item["id"] for item in inbox}
    for card_id, meta in raw.get("cards", {}).items():
        if card_id not in ids:
            continue
        if not isinstance(meta, dict) or meta.get("group", "inbox") not in GROUPS:
            raise ValidationError("Invalid board group.")
        group = meta.get("group", "inbox")
        clean = {"group": group}
        for key, cap in {"task_id": 64, "event_id": 64, "parent_id": 64, "action": 240,
                         "owner": 100, "context": 80, "rule": 40, "depends_card": 64}.items():
            clean[key] = str(meta.get(key, ""))[:cap]
        for key in ("x", "y"):
            if key in meta:
                clean[key] = integer(meta[key], "Card position", 0, 12000)
        clean["energy"] = integer(meta.get("energy", 2), "Energy needed", 1, 3)
        if meta.get("review_on"):
            clean["review_on"] = date.fromisoformat(meta["review_on"]).isoformat()
        if meta.get("minutes"):
            clean["minutes"] = integer(meta["minutes"], "Duration estimate", 1, 720)
        board["cards"][card_id] = clean
    active = raw.get("active", [])
    if not isinstance(active, list):
        raise ValidationError("Invalid work in progress.")
    board["active"] = list(dict.fromkeys(c for c in active if isinstance(c, str) and c in ids))
    board["focus"] = raw.get("focus", "") if raw.get("focus", "") in board["active"] else ""
    return board


def classify(facts):
    """Return a board and its explanation from explicit user answers."""
    if not isinstance(facts, dict):
        raise ValidationError("Answer the clarification questions first.")
    if not boolean(facts.get("actionable"), "Actionable"):
        group = facts.get("keep")
        if group in ("someday", "reference", "trash", "tickler"):
            return group, group
        if group == "calendar":
            return group, "date"
        raise ValidationError("Choose what to do with this item.")
    if facts.get("project"):
        return "projects", "project"
    if facts.get("delegated"):
        return "waiting", "delegate"
    if facts.get("fixed"):
        return "calendar", "date"
    if not str(facts.get("action", "")).strip():
        raise ValidationError("Enter the first action you can take.")
    estimate = integer(facts.get("minutes"), "Estimated minutes", 1, 720)
    if estimate < 2 and facts.get("done_now"):
        return "done", "fast"
    if facts.get("batch"):
        if estimate > 15 or facts.get("deadline") or facts.get("day"):
            raise ValidationError("Batch items must be small and flexible.")
        return "batch", "batch"
    return "next", "fast" if estimate < 2 else "next"


def find_card(doc, card_id):
    card = next((item for item in doc["inbox"] if item["id"] == card_id), None)
    if not card:
        raise ValidationError("This card no longer exists.")
    return card


def task_by_id(doc, task_id):
    return next((task for task in doc["tasks"] if task["id"] == task_id), None)


def add_task(doc, *, task_id=None, title, action, minutes, deadline=None, earliest=None,
             project_id="", dependencies=None, buffer_min=0, mandatory=False, priority=2):
    if deadline and not isinstance(deadline, str):
        raise ValidationError("Invalid deadline.")
    task = {"id": task_id or uuid4().hex, "title": title[:120], "next_action": action,
            "duration_min": ((minutes + SLOT - 1) // SLOT) * SLOT,
            "deadline": deadline, "earliest": earliest, "project_id": project_id,
            "dependencies": dependencies or [], "deadline_buffer_min": buffer_min, "mandatory": mandatory, "priority": priority}
    old = task_by_id(doc, task["id"])
    if old:
        task = {**old, **task, "lifecycle": "ready", "paused": False, "status": "todo"}
    doc["tasks"] = [item for item in doc["tasks"] if item["id"] != task["id"]] + [task]
    doc["demo_name"] = None
    return task["id"]


def capture(doc, card_id, value, *, parent="", x=None, y=None):
    title = text(value, "Card", 500)
    doc["inbox"].append({"id": card_id, "text": title, "captured_at": local_now().isoformat(timespec="seconds"),
                         "state": "open", "notes": ""})
    meta = {"group": "inbox", "parent_id": parent, "rule": "clarify"}
    if x is not None:
        meta.update(x=x, y=y)
    doc["gtd"]["cards"][card_id] = meta


def move_active(board, card_id, group):
    if group != "next":
        board["active"] = [entry for entry in board["active"] if entry != card_id]
        if board["focus"] == card_id:
            board["focus"] = ""


def route(doc, card_id, facts):
    card = find_card(doc, card_id)
    board = doc["gtd"]
    previous = board["cards"].get(card_id, {})
    group, rule = classify(facts)
    current_task = task_by_id(doc, previous.get("task_id"))
    linked_batch = previous.get("group") == "batch" and current_task
    if linked_batch and current_task["status"] != "done":
        raise ValidationError("Finish or delete this card's batch block before changing its group.")
    old_task_id = current_task["id"] if current_task and not linked_batch else ""
    parent = previous.get("parent_id", "")
    meta = {"group": group, "rule": rule, "parent_id": parent}
    if group == previous.get("group"):
        meta.update({k: previous[k] for k in ("x", "y") if k in previous})
    if group == "next":
        action = text(facts.get("action"), "Next action", 240)
        minutes = integer(facts.get("minutes"), "Estimated minutes", 1, 720)
        day = date.fromisoformat(facts["day"]).isoformat() if facts.get("day") else ""
        if day and facts.get("deadline"):
            raise ValidationError("Use either a required day or a deadline.")
        earliest = f"{day}T00:00" if day else None
        deadline = f"{(date.fromisoformat(day) + timedelta(days=1)).isoformat()}T00:00" if day else facts.get("deadline")
        parent_meta = board["cards"].get(parent)
        project = parent if parent_meta and parent_meta["group"] == "projects" else ""
        if project:
            pending = sum(item["project_id"] == project and item["status"] == "todo" and
                          item["lifecycle"] == "ready" and item["id"] != old_task_id for item in doc["tasks"])
            if pending >= board["settings"]["next_limit"]:
                raise ValidationError("This project has reached its next-action limit.")
        depends_card = str(facts.get("depends_card", ""))
        depends_id = board["cards"].get(depends_card, {}).get("task_id")
        if depends_card and (depends_card == card_id or not task_by_id(doc, depends_id)):
            raise ValidationError("The prerequisite must be another card with a task.")
        reserve = integer(facts.get("buffer_min", 0), "Deadline reserve", 0, 720, SLOT)
        task_id = add_task(doc, task_id=old_task_id or None, title=action, action=action, minutes=minutes,
                           earliest=earliest, deadline=deadline, project_id=project,
                           dependencies=[depends_id] if depends_id else None, buffer_min=reserve,
                           mandatory=bool(facts.get("mandatory")), priority=integer(facts.get("priority", 2), "Priority", 1, 3))
        meta.update(task_id=task_id, action=action, minutes=minutes, depends_card=depends_card,
                    context=str(facts.get("context") or "")[:80].strip(),
                    energy=integer(facts.get("energy", 2), "Energy needed", 1, 3))
    elif group == "calendar":
        if facts.get("fixed"):
            start = moment(facts.get("start")).isoformat(timespec="minutes")
            end = moment(facts.get("end")).isoformat(timespec="minutes")
            event_id = previous.get("event_id") or uuid4().hex
            doc["events"] = [event for event in doc["events"] if event["id"] != event_id] + [
                {"id": event_id, "title": card["text"][:120], "start": start, "end": end}]
            meta["event_id"] = event_id
            doc["demo_name"] = None
        else:
            meta["review_on"] = date.fromisoformat(facts.get("review_on") or "").isoformat()
    elif group == "waiting":
        meta["owner"] = text(facts.get("owner"), "Who is responsible", 100)
        if facts.get("follow_up"):
            follow_up = moment(facts["follow_up"]).isoformat(timespec="minutes")
            previous_id = old_task_id if previous.get("group") == "waiting" else ""
            title = f'Follow up with {meta["owner"]}: {card["text"]}'[:120]
            meta["task_id"] = add_task(doc, task_id=previous_id or None, title=title, action=title,
                                       minutes=SLOT, earliest=follow_up)
            meta["review_on"] = follow_up[:10]
    elif group in ("someday", "tickler"):
        default = (local_now().date() + timedelta(days=board["settings"]["review_days"])).isoformat()
        due = facts.get("review_on") or (default if group == "someday" else "")
        if not due:
            raise ValidationError("Choose the date when this card should return.")
        meta["review_on"] = date.fromisoformat(due).isoformat()
    elif group == "batch":
        meta.update(action=text(facts.get("action"), "Next action", 240),
                    minutes=integer(facts.get("minutes"), "Estimated minutes", 1, 15),
                    context=text(facts.get("context"), "Batch context", 80))
    if old_task_id and old_task_id != meta.get("task_id"):
        lifecycle = {"waiting": "waiting", "someday": "deferred"}.get(group, "needs_clarification")
        current_task["lifecycle"] = lifecycle
        if group == "done":
            current_task["status"] = "done"
        if not meta.get("task_id") and group != "calendar" and previous.get("group") != "waiting":
            meta["task_id"] = old_task_id
    if previous.get("event_id") and previous["event_id"] != meta.get("event_id"):
        doc["events"] = [event for event in doc["events"] if event["id"] != previous["event_id"]]
    board["cards"][card_id] = meta
    card["state"] = "archived" if group == "trash" else "clarified"
    move_active(board, card_id, group)


def batch(doc, selected_card_id):
    board = doc["gtd"]
    selected = board["cards"].get(selected_card_id, {})
    if selected.get("group") != "batch" or task_by_id(doc, selected.get("task_id")):
        raise ValidationError("Choose a batch card without a calendar block.")
    limit = board["settings"]["batch_min"]
    members, minutes = [], 0
    ordered = [selected] + [meta for card_id, meta in board["cards"].items() if card_id != selected_card_id]
    for meta in ordered:
        if meta.get("group") != "batch" or meta.get("context", "").casefold() != selected["context"].casefold():
            continue
        if task_by_id(doc, meta.get("task_id")) or minutes + meta["minutes"] > limit:
            continue
        members.append(meta)
        minutes += meta["minutes"]
    title = "Batch: " + selected["context"]
    task_id = add_task(doc, title=title, action="\n".join(meta["action"] for meta in members), minutes=minutes)
    for meta in members:
        meta["task_id"] = task_id


def handle_board(doc, operation, payload):
    board = doc.setdefault("gtd", empty_board())
    card_id = payload.get("id")
    if operation == "settings":
        settings = payload.get("settings")
        if not isinstance(settings, dict):
            raise ValidationError("Invalid board settings.")
        board["settings"].update(settings)
        return
    if operation == "capture":
        parent = payload.get("parent", "")
        if parent:
            find_card(doc, parent)
        capture(doc, uuid4().hex, payload.get("text"), parent=parent, x=payload.get("x"), y=payload.get("y"))
        return
    card = find_card(doc, card_id)
    meta = board["cards"].setdefault(card_id, {"group": "inbox", "rule": "clarify"})
    if operation == "move":
        meta["x"], meta["y"] = payload.get("x"), payload.get("y")
    elif operation == "edit":
        card["text"] = text(payload.get("text"), "Card", 500)
        card["notes"] = str(payload.get("notes", ""))[:500]
    elif operation == "return":
        task = task_by_id(doc, meta.get("task_id"))
        if task and meta["group"] == "batch" and task["status"] != "done":
            raise ValidationError("Finish or delete this card's batch block before returning it.")
        if task and meta["group"] != "batch" and task["status"] == "todo":
            task["lifecycle"] = "needs_clarification"
        event_id = meta.pop("event_id", None)
        if event_id:
            doc["events"] = [event for event in doc["events"] if event["id"] != event_id]
        meta.update(group="inbox", rule="clarify")
        card["state"] = "open"
        move_active(board, card_id, "inbox")
    elif operation == "route":
        route(doc, card_id, payload.get("facts"))
    elif operation == "batch":
        batch(doc, card_id)
    elif operation == "reopen":
        if meta.get("group") not in ("tickler", "someday", "trash", "reference"):
            raise ValidationError("Only stored items can be sent back to Inbox here.")
        meta.update(group="inbox", rule="clarify")
        meta.pop("review_on", None)
        card["state"] = "open"
    elif operation == "focus":
        if board["focus"] == card_id:
            board["focus"] = ""
        else:
            task = task_by_id(doc, meta.get("task_id"))
            if meta["group"] != "next" or not task or task["status"] == "done" or task["paused"] or task["lifecycle"] != "ready":
                raise ValidationError("Focus requires a ready action.")
            if any(task_by_id(doc, dep)["status"] != "done" for dep in task["dependencies"]):
                raise ValidationError("Finish the prerequisite before starting this action.")
            if card_id not in board["active"]:
                active = [entry for entry in board["active"] if (existing := task_by_id(
                    doc, board["cards"].get(entry, {}).get("task_id"))) and existing["status"] != "done"]
                if len(active) >= board["settings"]["wip_limit"]:
                    raise ValidationError("Finish or release an active action before starting another.")
                board["active"] = active + [card_id]
            board["focus"] = card_id
    elif operation == "release":
        move_active(board, card_id, "inbox")
    elif operation == "done":
        if meta["group"] not in ("next", "batch"):
            raise ValidationError("Only action or batch cards can be completed.")
        task = task_by_id(doc, meta.get("task_id"))
        if task and meta["group"] == "next":
            task.update(status="done", pinned_start=None)
        meta.update(group="done", rule="next")
        card["state"] = "clarified"
        if task and not any(entry.get("group") == "batch" and entry.get("task_id") == task["id"]
                            for entry in board["cards"].values()):
            task.update(status="done", pinned_start=None)
        move_active(board, card_id, "done")
    else:
        raise ValidationError("Unknown board operation.")


def board_view(doc):
    board = doc.get("gtd") or empty_board()
    tasks = {task["id"]: task for task in doc["tasks"]}
    planned = {block["task_id"]: block for block in (doc.get("plan") or {}).get("blocks", [])}
    events = {event["id"]: event for event in doc["events"]}
    cards = {}
    for card in doc["inbox"]:
        meta = dict(board["cards"].get(card["id"], {}))
        meta.setdefault("group", {"open": "inbox", "clarified": "next", "archived": "trash"}[card["state"]])
        meta["reason"] = RULES.get(meta.get("rule"), RULES["clarify"])
        task = tasks.get(meta.get("task_id"))
        if task and task["status"] == "done" and meta["group"] == "next":
            meta["group"] = "done"
        if task and task["status"] == "todo" and meta["group"] == "next":
            meta["group"] = {"waiting": "waiting", "deferred": "someday",
                             "needs_clarification": "inbox"}.get(task["lifecycle"], "next")
        meta["plan"] = planned.get(meta.get("task_id")) if not doc.get("plan_outdated") else None
        meta["event"] = events.get(meta.get("event_id"))
        cards[card["id"]] = meta
    active = [card_id for card_id in board["active"] if cards.get(card_id, {}).get("group") == "next"]
    return {**board, "cards": cards, "active": active,
            "focus": board["focus"] if board["focus"] in active else ""}
