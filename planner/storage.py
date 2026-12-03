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


MAX_ATTACHMENT = 20 * 1024 * 1024
MAX_ATTACHMENT_STORE = 100 * 1024 * 1024


class Store:
    def __init__(self, path):
        self.path = str(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        with self.connect() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
            conn.execute("""CREATE TABLE IF NOT EXISTS attachment (
                         id TEXT PRIMARY KEY, card_id TEXT NOT NULL, name TEXT NOT NULL,
                         mime TEXT NOT NULL, content BLOB NOT NULL)""")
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

    def change(self, revision, transform, *, calendar_change=True):
        with self.lock, self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            doc = json.loads(conn.execute("SELECT payload FROM state WHERE id=1").fetchone()[0])
            if type(revision) is not int or doc["revision"] != revision:
                raise ConflictError("Data changed in another tab. Refresh the page and try again.")
            original_cards = {item["id"] for item in doc.get("inbox", [])}
            if calendar_change is None:
                before = json.dumps([doc["tasks"], doc["events"], doc["demo_name"]], sort_keys=True)
            updated = transform(doc)
            checked = validate_document(updated)
            checked.update(revision=doc["revision"] + 1, plan=doc.get("plan"), demo_name=updated.get("demo_name"))
            checked["google_events"] = doc.get("google_events", [])
            if calendar_change is None:
                after = json.dumps([checked["tasks"], checked["events"], checked["demo_name"]], sort_keys=True)
                calendar_change = before != after
            if not calendar_change and checked["plan"] and checked["plan"]["source_revision"] == revision:
                checked["plan"]["source_revision"] = checked["revision"]
            removed = original_cards - {item["id"] for item in checked["inbox"]}
            conn.executemany("DELETE FROM attachment WHERE card_id=?", ((card_id,) for card_id in removed))
            conn.execute("UPDATE state SET payload=? WHERE id=1", (json.dumps(checked, ensure_ascii=False),))
            return checked

    def attachments(self):
        with self.lock, self.connect() as conn:
            rows = conn.execute("SELECT id,card_id,name,mime,length(content) FROM attachment ORDER BY rowid").fetchall()
        return [dict(zip(("id", "card_id", "name", "mime", "size"), row)) for row in rows]

    def attachment(self, attachment_id):
        with self.lock, self.connect() as conn:
            return conn.execute("SELECT name,mime,content FROM attachment WHERE id=?", (attachment_id,)).fetchone()

    def add_attachment(self, attachment_id, card_id, name, mime, content):
        from .models import ValidationError
        from .task_graph import find_card
        with self.lock, self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            doc = json.loads(conn.execute("SELECT payload FROM state WHERE id=1").fetchone()[0])
            find_card(doc, card_id)
            total = conn.execute("SELECT coalesce(sum(length(content)),0) FROM attachment").fetchone()[0]
            count = conn.execute("SELECT count(*) FROM attachment WHERE card_id=?", (card_id,)).fetchone()[0]
            if total + len(content) > MAX_ATTACHMENT_STORE or count >= 20:
                raise ValidationError("Attachment storage limit reached.")
            conn.execute("INSERT INTO attachment VALUES (?,?,?,?,?)", (attachment_id, card_id, name, mime, content))

    def delete_attachment(self, attachment_id):
        with self.lock, self.connect() as conn:
            conn.execute("DELETE FROM attachment WHERE id=?", (attachment_id,))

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
