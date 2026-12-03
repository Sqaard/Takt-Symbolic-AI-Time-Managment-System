"""Local single-user HTTP application. Python 3.10+; standard library only."""
from __future__ import annotations

import argparse
from contextlib import nullcontext
from datetime import datetime, timezone
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import socket
import sys
from tempfile import TemporaryDirectory
import traceback
from urllib.parse import parse_qs, quote, urlparse
import webbrowser
from datetime import datetime

from planner.demo import demo_document
from planner.models import MOSCOW, ValidationError, local_now, moment, text, validate_document
from planner.search import solve
from planner.storage import ConflictError, MAX_ATTACHMENT, Store
from planner.task_graph import board_view, find_card, handle_board
from planner.google_calendar import GoogleCalendar, GoogleError
from planner.habits import expand_habits, planning_document, validate_habit
from planner.inbox_extraction import DeepSeekExtractor, ExtractionError, read_key

ROOT = Path(__file__).resolve().parent
MAX_BODY = 2 * 1024 * 1024
INLINE_MEDIA = {"image/png", "image/jpeg", "image/gif", "image/webp", "image/avif",
                "video/mp4", "video/webm", "video/ogg", "video/quicktime"}


def public_state(doc):
    plan = doc.get("plan")
    doc["plan_outdated"] = bool(plan and (plan["source_revision"] != doc["revision"] or
                                        plan["generated_at"][:10] != local_now().date().isoformat()))
    doc["server_now"] = local_now().isoformat(timespec="minutes")
    doc["habits"] = doc.get("habits", [])
    doc["habit_tasks"], doc["habit_events"] = expand_habits(doc)
    doc["inbox"] = doc.get("inbox", [])
    doc["daily_highlights"] = doc.get("daily_highlights", {})
    doc["reviews"] = doc.get("reviews", [])
    return doc


def ical_escape(value):
    return str(value).replace("\\", "\\\\").replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\n").replace(";", "\\;").replace(",", "\\,")


def fold_ical(line):
    """RFC 5545: fold at 75 OCTETS without splitting UTF-8 characters."""
    chunks, current, size = [], "", 0
    for char in line:
        width = len(char.encode("utf-8"))
        if size + width > 75:
            chunks.append(current)
            current, size = " ", 1
        current += char
        size += width
    chunks.append(current)
    return "\r\n".join(chunks)


def export_ical(doc):
    plan = doc.get("plan")
    if not plan or public_state(dict(doc))["plan_outdated"]:
        raise ConflictError("Build an up-to-date plan before exporting it.")
    stamp = datetime.now(MOSCOW).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Takt//Symbolic Planner 1.0//EN", "CALSCALE:GREGORIAN", "METHOD:PUBLISH", "X-WR-CALNAME:Takt — task schedule"]
    for block in plan["blocks"]:
        def utc(value):
            return moment(value).replace(tzinfo=MOSCOW).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        lines.extend(["BEGIN:VEVENT", f'UID:{block["task_id"]}@takt.local', f"DTSTAMP:{stamp}",
                      f'DTSTART:{utc(block["start"])}', f'DTEND:{utc(block["end"])}',
                      "SUMMARY:" + ical_escape(block["title"]),
                      "DESCRIPTION:" + ical_escape("Scheduled with Takt. A calendar block does not mean the task is complete.\n" + "\n".join(block["reasons"])),
                      "STATUS:CONFIRMED", "TRANSP:OPAQUE", "END:VEVENT"])
    lines.append("END:VCALENDAR")
    return ("\r\n".join(fold_ical(line) for line in lines) + "\r\n").encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    server_version = "Takt/1.2"

    def __init__(self, *args, store, token, **kwargs):
        self.store, self.csrf_token = store, token
        super().__init__(*args, **kwargs)

    def log_message(self, fmt, *args):
        if self.path.startswith("/oauth/google/callback"):
            return  # Authorization codes must never appear in request logs.
        if not self.path.startswith("/api/state"):
            super().log_message(fmt, *args)

    def state(self, doc=None):
        result = public_state(doc if doc is not None else self.store.get())
        result["board"] = board_view(result)
        result["attachments"] = self.store.attachments()
        result["inbox_extraction"] = self.server.inbox_extractor is not None
        result.pop("gtd", None)
        if self.server.google is None:
            result["public_demo"] = True
            return result
        result["google"] = self.server.google.status()
        result["google"]["redirect_uri"] = f"http://127.0.0.1:{self.server.server_port}/oauth/google/callback"
        return result

    def respond(self, status, payload, content_type="application/json; charset=utf-8", attachment=None):
        if not isinstance(payload, bytes):
            payload = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if attachment:
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(attachment, safe='')}")
        self.end_headers()
        self.wfile.write(payload)

    def valid_host(self):
        # Bind locally and reject DNS-rebinding hosts. No cross-origin writes.
        return self.headers.get("Host") in (f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}")

    def do_GET(self):
        try:
            if not self.valid_host():
                return self.respond(403, {"error": "Open the app using localhost or 127.0.0.1."})
            path = urlparse(self.path).path
            if self.server.google is None and path in ("/oauth/google/callback", "/google-setup"):
                return self.respond(404, {"error": "Page not found."})
            if path == "/oauth/google/callback":
                query = parse_qs(urlparse(self.path).query)
                try:
                    self.server.google.callback(query.get("state", [""])[0], query.get("code", [""])[0], "error" in query)
                except GoogleError as exc:
                    self.server.google.last_error = str(exc)
                self.send_response(303)
                self.send_header("Location", "/?google=returned")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if path == "/api/state":
                result = self.state()
                result["csrf_token"] = self.csrf_token
                return self.respond(200, result)
            if path.startswith("/api/attachment/"):
                file = self.store.attachment(path.rsplit("/", 1)[-1])
                if not file:
                    return self.respond(404, {"error": "Attachment not found."})
                name, mime, content = file
                download = mime not in INLINE_MEDIA or "download" in parse_qs(urlparse(self.path).query, keep_blank_values=True)
                return self.respond(200, content, "application/octet-stream" if download else mime, name if download else None)
            if path == "/google-setup":
                return self.respond(200, (ROOT / "web" / "google-setup.html").read_bytes(), "text/html; charset=utf-8")
            if path == "/api/export.json":
                doc = self.store.get()
                backup = {k: doc.get(k, {} if k in ("habit_overrides", "daily_highlights", "gtd") else []) for k in ("schema_version", "settings", "tasks", "events", "habits", "habit_overrides", "inbox", "daily_highlights", "reviews", "gtd")}
                return self.respond(200, json.dumps(backup, ensure_ascii=False, indent=2).encode("utf-8"), attachment="takt-backup.json")
            if path == "/api/export.ics":
                return self.respond(200, export_ical(self.store.get()), "text/calendar; charset=utf-8", "takt-plan.ics")
            files = {"/": ("index.html", "text/html; charset=utf-8"),
                     "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                     "/task-graph.js": ("task-graph.js", "text/javascript; charset=utf-8"),
                     "/task-graph.css": ("task-graph.css", "text/css; charset=utf-8"),
                     "/knowledge-graph.js": ("knowledge-graph.js", "text/javascript; charset=utf-8"),
                     "/knowledge-graph.css": ("knowledge-graph.css", "text/css; charset=utf-8"),
                     "/calendar-fields.js": ("calendar-fields.js", "text/javascript; charset=utf-8"),
                     "/calendar-fields.css": ("calendar-fields.css", "text/css; charset=utf-8"),
                     "/style.css": ("style.css", "text/css; charset=utf-8"),
                     "/favicon.svg": ("favicon.svg", "image/svg+xml")}
            if path not in files:
                return self.respond(404, {"error": "Page not found."})
            filename, kind = files[path]
            return self.respond(200, (ROOT / "web" / filename).read_bytes(), kind)
        except (ValidationError, ConflictError) as exc:
            self.respond(409, {"error": str(exc)})
        except Exception:
            traceback.print_exc()
            self.respond(500, {"error": "Server error. See the terminal for details."})

    def do_POST(self):
        try:
            if not self.valid_host() or self.headers.get("X-Takt-Token") != self.csrf_token:
                # Drain a bounded rejected request before closing, avoiding a
                # Windows TCP reset that can swallow the explanatory response.
                rejected_length = int(self.headers.get("Content-Length", "0"))
                if 0 < rejected_length <= MAX_BODY:
                    self.rfile.read(rejected_length)
                return self.respond(403, {"error": "Refresh the app and try again."})
            length = int(self.headers.get("Content-Length", "0"))
            path = urlparse(self.path).path
            if path == "/api/attachment/upload":
                if not 0 < length <= MAX_ATTACHMENT:
                    self.close_connection = True
                    return self.respond(413, {"error": "Attachments can be up to 20 MB."})
                query = parse_qs(urlparse(self.path).query)
                filename = text(query.get("name", [""])[0], "Filename", 180)
                mime = self.headers.get_content_type()
                content = self.rfile.read(length)
                if len(content) != length:
                    raise ValidationError("The file upload was interrupted.")
                self.store.add_attachment(secrets.token_hex(16), query.get("card", [""])[0], filename, mime, content)
                return self.respond(200, self.state())
            if not 0 < length <= MAX_BODY:
                return self.respond(413, {"error": "Request size must be between 1 byte and 2 MB."})
            if not self.headers.get("Content-Type", "").startswith("application/json"):
                return self.respond(415, {"error": "Expected application/json."})
            try:
                body = json.loads(self.rfile.read(length))
            except (ValueError, UnicodeDecodeError):
                raise ValidationError("Could not read JSON.")
            if not isinstance(body, dict):
                raise ValidationError("Expected a JSON object.")
            if path == "/api/board/extract":
                extractor = self.server.inbox_extractor
                if extractor is None:
                    return self.respond(503, {"error": "DeepSeek is unavailable in this instance."})
                document = self.store.get()
                card = find_card(document, body.get("id"))
                return self.respond(200, extractor.extract(card["text"]))
            if path == "/api/attachment/delete":
                self.store.delete_attachment(body.get("id"))
                return self.respond(200, self.state())
            if path.startswith("/api/google/"):
                google = self.server.google
                if google is None:
                    return self.respond(404, {"error": "Google Calendar is unavailable in the public demo."})
                if path == "/api/google/configure":
                    google.configure(body.get("client_config"))
                elif path == "/api/google/connect":
                    url = google.authorization_url(self.state()["google"]["redirect_uri"])
                    return self.respond(200, {"authorization_url": url, "opened": webbrowser.open(url)})
                elif path == "/api/google/calendars":
                    google.refresh_calendars()
                elif path == "/api/google/options":
                    google.set_options(body.get("selected_ids", []), body.get("enabled", False), body.get("auto_sync", True), body.get("mirror_sources", True))
                elif path == "/api/google/sync":
                    if not google.status()["enabled"]:
                        raise ValidationError("Enable live sync and select source calendars first.")
                    google.build_plan(body.get("revision"))
                elif path == "/api/google/disconnect":
                    google.disconnect()
                else:
                    raise ValidationError("Unknown Google operation.")
                return self.respond(200, self.state())
            if path == "/api/plan":
                revision = body.get("revision")
                if self.server.google is not None:
                    return self.respond(200, self.state(self.server.google.build_plan(revision)))
                doc = self.store.get()
                if revision is not None and revision != doc["revision"]:
                    raise ConflictError("Data changed. Refresh the page.")
                plan = solve(planning_document(doc))
                return self.respond(200, self.state(self.store.save_plan(doc["revision"], plan)))

            def transform(doc):
                if path.startswith("/api/board/"):
                    handle_board(doc, path.rsplit("/", 1)[-1], body)
                elif path == "/api/settings":
                    doc["settings"] = body.get("settings")
                    doc["demo_name"] = None
                elif path == "/api/calendar/view":
                    for field in ("start_date", "horizon_days"):
                        if field in body:
                            doc["settings"][field] = body[field]
                elif path == "/api/inbox/save":
                    item = body.get("item")
                    if not isinstance(item, dict):
                        raise ValidationError("No inbox item was provided.")
                    item = {"id": item.get("id") or secrets.token_hex(12), "text": item.get("text"),
                            "captured_at": item.get("captured_at") or local_now().isoformat(timespec="seconds"),
                            "state": item.get("state", "open"), "notes": item.get("notes", "")}
                    doc["inbox"] = [x for x in doc.get("inbox", []) if x["id"] != item["id"]] + [item]
                elif path == "/api/inbox/delete":
                    doc["inbox"] = [x for x in doc.get("inbox", []) if x["id"] != body.get("id")]
                elif path == "/api/highlight":
                    day, task_id = body.get("date"), body.get("task_id")
                    if not isinstance(day, str) or (task_id is not None and not isinstance(task_id, str)):
                        raise ValidationError("Invalid daily highlight.")
                    if task_id is None:
                        doc.setdefault("daily_highlights", {}).pop(day, None)
                    elif not any(t["id"] == task_id for t in doc["tasks"]):
                        raise ValidationError("Highlight task was not found.")
                    else:
                        doc.setdefault("daily_highlights", {})[day] = task_id
                elif path == "/api/review":
                    kind, notes = body.get("kind", "daily"), body.get("notes", "")
                    if kind not in ("daily", "weekly"):
                        raise ValidationError("Unknown review type.")
                    record = {"id": secrets.token_hex(12), "kind": kind, "date": body.get("date") or local_now().date().isoformat(),
                              "notes": str(notes)[:1000], "completed_at": local_now().isoformat(timespec="seconds")}
                    doc.setdefault("reviews", []).append(record)
                elif path == "/api/use-plan":
                    doc["demo_name"] = None
                elif path == "/api/habits/save":
                    habit = validate_habit(body.get("item"))
                    doc["habits"] = [h for h in doc.get("habits", []) if h["id"] != habit["id"]] + [habit]
                    doc["demo_name"] = None
                elif path == "/api/habits/delete":
                    hid = body.get("id")
                    doc["habits"] = [h for h in doc.get("habits", []) if h["id"] != hid]
                    doc["habit_overrides"] = {k: v for k, v in doc.get("habit_overrides", {}).items() if not k.startswith(f"hr_{hid}_")}
                    doc["demo_name"] = None
                elif path == "/api/habit-session":
                    occurrences, _ = expand_habits(doc)
                    tid = body.get("id")
                    if not any(t["id"] == tid for t in occurrences):
                        raise ValidationError("This habit session is no longer in the current period. Refresh the plan.")
                    patch = body.get("patch")
                    if not isinstance(patch, dict) or any(k not in ("status", "paused", "pinned_start", "duration_min") for k in patch):
                        raise ValidationError("Invalid habit-session change.")
                    doc.setdefault("habit_overrides", {})[tid] = {**doc.get("habit_overrides", {}).get(tid, {}), **patch}
                elif path in ("/api/tasks/save", "/api/events/save"):
                    key = "tasks" if "tasks" in path else "events"
                    item = body.get("item")
                    if not isinstance(item, dict):
                        raise ValidationError("No task or event was provided.")
                    inbox_id = body.get("inbox_id")
                    if key == "tasks" and inbox_id is not None:
                        note = next((note for note in doc.get("inbox", []) if note["id"] == inbox_id), None)
                        if note is None or note["state"] != "open":
                            raise ValidationError("This Inbox note is no longer open.")
                        note["state"] = "clarified"
                    doc[key] = [x for x in doc[key] if x["id"] != item.get("id")] + [item]
                    doc["demo_name"] = None
                elif path in ("/api/tasks/delete", "/api/events/delete"):
                    key = "tasks" if "tasks" in path else "events"
                    if key == "tasks":
                        children = [t["title"] for t in doc["tasks"] if body.get("id") in t["dependencies"] and t["id"] != body.get("id")]
                        if children:
                            raise ValidationError("First remove the dependency from these tasks: " + ", ".join(children))
                    doc[key] = [x for x in doc[key] if x["id"] != body.get("id")]
                    doc["demo_name"] = None
                elif path == "/api/demo":
                    name = body.get("name", "study")
                    if name not in ("study", "overload", "cycle", "search"):
                        raise ValidationError("Unknown scenario.")
                    doc.update(demo_document(name), demo_name=name, habits=[], habit_overrides={})
                    doc["plan"] = None
                elif path == "/api/import":
                    doc.update(validate_document(body.get("document")), demo_name=None)
                    doc["plan"] = None
                elif path == "/api/clear":
                    doc.update(tasks=[], events=[], habits=[], habit_overrides={}, plan=None, demo_name=None)
                else:
                    raise ValidationError("Unknown operation.")
                return doc

            result = self.store.change(body.get("revision"), transform,
                                       calendar_change=None if path.startswith("/api/board/") else True)
            return self.respond(200, self.state(result))
        except ExtractionError as exc:
            self.respond(502, {"error": str(exc)})
        except GoogleError as exc:
            self.server.google.last_error = str(exc)
            self.respond(400, {"error": str(exc)})
        except ConflictError as exc:
            self.respond(409, {"error": str(exc)})
        except (ValidationError, ValueError, TypeError) as exc:
            self.respond(400, {"error": str(exc)})
        except Exception:
            traceback.print_exc()
            self.respond(500, {"error": "Server error. See the terminal for details."})


class LocalServer(ThreadingHTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        # Windows SO_REUSEADDR can silently share another app's listening port.
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def make_server(store, port=8840, google=None, *, public_demo=False, inbox_extractor=None):
    server = LocalServer(("127.0.0.1", port), partial(Handler, store=store, token=secrets.token_urlsafe(32)))
    server.google = None if public_demo else google or GoogleCalendar(store)
    server.inbox_extractor = None if public_demo else inbox_extractor
    return server


def main():
    parser = argparse.ArgumentParser(description="Takt — symbolic personal planner")
    parser.add_argument("--port", type=int, default=8840)
    storage = parser.add_mutually_exclusive_group()
    storage.add_argument("--data", type=Path, default=ROOT / "data" / "takt.sqlite3")
    storage.add_argument("--public-demo", action="store_true", help="Use temporary sample data with Google Calendar disabled")
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--deepseek-key-file", type=Path, help="Read the DeepSeek credential from this file")
    args = parser.parse_args()
    demo_dir = TemporaryDirectory(prefix="takt-public-demo-") if args.public_demo else nullcontext()
    with demo_dir as temp:
        data = Path(temp) / "demo.sqlite3" if temp else args.data
        return serve(data, args)


def serve(data, args):
    store = Store(data)
    try:
        key = "" if args.public_demo else read_key(args.deepseek_key_file)
        extractor = (DeepSeekExtractor(key_file=args.deepseek_key_file) if args.deepseek_key_file
                     else DeepSeekExtractor(key)) if key else None
        server = make_server(store, args.port, public_demo=args.public_demo, inbox_extractor=extractor)
    except ExtractionError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"Cannot start server: {exc}. Try: python app.py --port 8841", file=sys.stderr)
        return 1
    url = f"http://127.0.0.1:{server.server_port}"
    print(f"Takt is running: {url}\nData: {data}\nStop: Ctrl+C", flush=True)
    if server.google is not None:
        server.google.start()
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if server.google is not None:
            server.google.stop()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
