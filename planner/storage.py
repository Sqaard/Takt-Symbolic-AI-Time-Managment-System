"""SQLite persistence with optimistic revision checks and atomic transactions."""
import json
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import threading

from .demo import demo_document
from .models import validate_document


class ConflictError(ValueError):
    pass


class Store:
    def __init__(self, path):
        self.path = str(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        with self.connect() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
            if conn.execute("SELECT 1 FROM state WHERE id=1").fetchone() is None:
                doc = validate_document(demo_document())
                doc.update(revision=1, plan=None, demo_name="study")
                conn.execute("INSERT INTO state VALUES (1, ?)", (json.dumps(doc, ensure_ascii=False),))

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path, timeout=10)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def get(self):
        with self.lock, self.connect() as conn:
            return json.loads(conn.execute("SELECT payload FROM state WHERE id=1").fetchone()[0])

    def change(self, revision, transform):
        with self.lock, self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            doc = json.loads(conn.execute("SELECT payload FROM state WHERE id=1").fetchone()[0])
            if type(revision) is not int or doc["revision"] != revision:
                raise ConflictError("Data changed in another tab. Refresh the page and try again.")
            updated = transform(doc)
            checked = validate_document(updated)
            checked.update(revision=doc["revision"] + 1, plan=doc.get("plan"), demo_name=updated.get("demo_name"))
            checked["google_events"] = doc.get("google_events", [])
            conn.execute("UPDATE state SET payload=? WHERE id=1", (json.dumps(checked, ensure_ascii=False),))
            return checked

    def save_plan(self, revision, plan):
        with self.lock, self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            doc = json.loads(conn.execute("SELECT payload FROM state WHERE id=1").fetchone()[0])
            if doc["revision"] != revision:
                raise ConflictError("Tasks changed during computation. Rebuild the plan.")
            doc["plan"] = plan
            conn.execute("UPDATE state SET payload=? WHERE id=1", (json.dumps(doc, ensure_ascii=False),))
            return doc

    def update_google(self, revision, events, patches):
        """Apply one coherent external snapshot without overwriting local edits."""
        from .models import validate_task
        from .habits import expand_habits
        with self.lock, self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            doc = json.loads(conn.execute("SELECT payload FROM state WHERE id=1").fetchone()[0])
            if doc["revision"] != revision:
                raise ConflictError("Local data changed during Google sync. Retry sync.")
            tasks = [validate_task({**task, **patches.get(task["id"], {})}) for task in doc["tasks"]]
            occurrences, _ = expand_habits(doc)
            overrides = dict(doc.get("habit_overrides", {}))
            for occurrence in occurrences:
                tid = occurrence["id"]
                if tid in patches:
                    allowed = {k: v for k, v in patches[tid].items() if k in ("status", "paused", "pinned_start", "duration_min")}
                    overrides[tid] = {**overrides.get(tid, {}), **allowed}
            if events != doc.get("google_events", []) or tasks != doc["tasks"] or overrides != doc.get("habit_overrides", {}):
                doc["revision"] += 1
                doc["tasks"] = tasks
                doc["google_events"] = events
                doc["habit_overrides"] = overrides
                conn.execute("UPDATE state SET payload=? WHERE id=1", (json.dumps(doc, ensure_ascii=False),))
            return doc
