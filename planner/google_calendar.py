"""Google OAuth and a dedicated-calendar sync, isolated from symbolic reasoning.

Google libraries are imported lazily so offline planning stays available.
Tokens and client secrets never enter the planner DB, HTTP state, JSON backups
or submission ZIP. Windows uses user-bound DPAPI in LocalAppData.
"""
from __future__ import annotations

import base64
import ctypes
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import threading
import time
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .models import MOSCOW, ValidationError, activity_gaps, local_now, moment
from .search import solve
from .storage import ConflictError
from .habits import planning_document

SCOPES = ["https://www.googleapis.com/auth/calendar.readonly",
          "https://www.googleapis.com/auth/calendar.app.created"]
API = "https://www.googleapis.com/calendar/v3/"
AUTH_URI = "https://accounts.google.com/o/oauth2/auth"
TOKEN_URI = "https://oauth2.googleapis.com/token"
SYNC_SECONDS = 300


class GoogleError(ValueError):
    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status


class SecretFile:
    """Atomic local credential file. DPAPI ciphertext on Windows; 0600 elsewhere."""
    def __init__(self, db_path):
        profile = hashlib.sha256(str(Path(db_path).resolve()).encode()).hexdigest()[:20]
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share"))
        self.path = base / "Takt" / profile / "google-connection.json"

    @staticmethod
    def protect(raw, decrypt=False):
        from ctypes import wintypes

        class Blob(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_byte))]

        buffer = ctypes.create_string_buffer(raw)
        source = Blob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte)))
        target = Blob()
        crypt = ctypes.WinDLL("crypt32", use_last_error=True)
        function = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
        function.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                             ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        function.restype = wintypes.BOOL
        if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
            raise GoogleError("Windows could not unlock the saved Google connection. Reconnect on this Windows account.")
        try:
            return ctypes.string_at(target.data, target.size)
        finally:
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.LocalFree.argtypes = [ctypes.c_void_p]
            kernel.LocalFree(ctypes.cast(target.data, ctypes.c_void_p))

    def load(self):
        if not self.path.exists():
            return {}
        envelope = json.loads(self.path.read_text(encoding="utf-8"))
        if envelope.get("format") == "windows-dpapi":
            return json.loads(self.protect(base64.b64decode(envelope["data"]), decrypt=True))
        if os.name == "nt":
            raise GoogleError("Unsupported Google credential format. Configure the connection again.")
        return envelope["data"]

    def save(self, value):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            raw = json.dumps(value).encode()
            envelope = {"format": "windows-dpapi", "data": base64.b64encode(self.protect(raw)).decode()}
        else:
            envelope = {"format": "local-user-only", "data": value}
        temp = self.path.with_suffix(".tmp")
        with open(temp, "w", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as handle:
            json.dump(envelope, handle)
        os.replace(temp, self.path)
        if os.name != "nt":
            os.chmod(self.path, 0o600)


def google_time(part, default_zone="Asia/Shanghai"):
    """Normalize offsets, all-day dates and calendar time zones to Shanghai."""
    try:
        zone = ZoneInfo(part.get("timeZone") or default_zone)
        value = part.get("dateTime") or part["date"]
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=zone)
        return parsed.astimezone(MOSCOW).replace(tzinfo=None)
    except (KeyError, ValueError, ZoneInfoNotFoundError, TypeError):
        raise GoogleError("A Google event has an invalid date or unsupported time zone. Sync stopped before publishing.")


def rounded_time(value, up=False):
    if up and (value.second or value.microsecond):
        value += timedelta(minutes=1)
    return value.replace(second=0, microsecond=0).isoformat(timespec="minutes")


def busy_event(event, calendar_id, zone):
    if event.get("status") == "cancelled" or event.get("transparency") == "transparent":
        return None
    if event.get("eventType") == "workingLocation":
        return None
    if any(a.get("self") and a.get("responseStatus") == "declined" for a in event.get("attendees", [])):
        return None
    start = google_time(event.get("start", {}), zone)
    end = google_time(event.get("end", {}), zone)
    if end <= start:
        raise GoogleError("A Google event ends before it starts. Sync stopped before publishing.")
    digest = hashlib.sha256((calendar_id + ":" + event["id"]).encode()).hexdigest()[:36]
    return {"id": "google-" + digest, "title": event.get("summary") or "Busy (Google Calendar)",
            "start": rounded_time(start), "end": rounded_time(end, up=True),
            "source": "google", "calendar_id": calendar_id}


class GoogleCalendar:
    def __init__(self, store, secret_file=None, client_factory=None):
        self.store = store
        self.vault = secret_file or SecretFile(store.path)
        self.lock = threading.RLock()
        self.pending = {}
        self.client_factory = client_factory
        self.stop_event = threading.Event()
        self.thread = None
        self.last_error = None
        try:
            self.data = self.vault.load()
        except (GoogleError, ValueError, OSError) as exc:
            self.data = {}
            self.last_error = str(exc)
        self.data.setdefault("owner", secrets.token_hex(16))
        self.data.setdefault("links", {})

    def persist(self):
        self.vault.save(self.data)

    def status(self):
        with self.lock:
            return {"configured": bool(self.data.get("client")), "connected": bool(self.data.get("credentials")),
                    "enabled": bool(self.data.get("enabled")), "auto_sync": self.data.get("auto_sync", True),
                    "calendar_id": self.data.get("calendar_id"), "calendar_url": self.data.get("calendar_url"),
                    "mirror_sources": self.data.get("mirror_sources", True),
                    "calendars": self.data.get("calendars", []), "selected_ids": self.data.get("selected_ids", []),
                    "last_sync": self.data.get("last_sync"), "last_error": self.last_error,
                    "last_result": self.data.get("last_result"), "interval_seconds": SYNC_SECONDS}

    def configure(self, config):
        if not isinstance(config, dict) or not isinstance(config.get("web"), dict):
            raise ValidationError("Upload a Google OAuth client JSON for a Web application, not a service account or Desktop app.")
        raw = config["web"]
        if not isinstance(raw.get("client_id"), str) or not raw["client_id"].endswith(".apps.googleusercontent.com") or not isinstance(raw.get("client_secret"), str) or not raw["client_secret"]:
            raise ValidationError("The JSON must include a Google client_id and client_secret.")
        client = {"web": {"client_id": raw["client_id"], "client_secret": raw["client_secret"],
                          "auth_uri": AUTH_URI, "token_uri": TOKEN_URI}}
        with self.lock:
            if self.data.get("credentials"):
                raise ValidationError("Disconnect the current Google account before changing the OAuth client.")
            self.data["client"] = client
            self.pending.clear()
            self.last_error = None
            self.persist()

    def authorization_url(self, redirect_uri):
        try:
            from google_auth_oauthlib.flow import Flow
        except ImportError:
            raise GoogleError("Google libraries are missing. Run setup.bat, then restart Takt with run.bat.")
        with self.lock:
            if self.data.get("credentials"):
                raise ValidationError("Disconnect the current account before starting a different sign-in.")
            if not self.data.get("client"):
                raise ValidationError("Upload your Google OAuth client JSON first.")
            state = secrets.token_urlsafe(32)
            flow = Flow.from_client_config(self.data["client"], scopes=SCOPES, state=state,
                                           redirect_uri=redirect_uri, autogenerate_code_verifier=True)
            url, _ = flow.authorization_url(access_type="offline", prompt="consent select_account")
            self.pending = {state: (flow, time.monotonic() + 600)}
            return url

    def callback(self, state, code, denied=False):
        with self.lock:
            pending = self.pending.pop(state, None)
            if not pending or pending[1] < time.monotonic():
                raise GoogleError("This Google sign-in has expired or is invalid. Start Connect with Google again.")
            if denied:
                self.last_error = "Google access was not granted. You can try connecting again."
                return
            if not code:
                raise GoogleError("Google did not return an authorization code.")
            flow = pending[0]
            try:
                flow.fetch_token(code=code)
                credentials = flow.credentials
            except Exception:
                raise GoogleError("Google could not complete sign-in. Check the client, redirect URI and requested permissions.")
            granted = credentials.granted_scopes or credentials.scopes or []
            granted = set(granted.split() if isinstance(granted, str) else granted)
            if not set(SCOPES) <= granted:
                raise GoogleError("Both requested Calendar permissions are needed. Connect again and allow both.")
            if not credentials.refresh_token:
                raise GoogleError("No offline refresh token was returned. Reconnect and grant offline access.")
            # Reauthorization may select a different account: reset account-bound IDs.
            self.data = {"client": self.data["client"], "owner": self.data["owner"],
                         "credentials": json.loads(credentials.to_json()), "links": {},
                         "enabled": False, "auto_sync": True, "selected_ids": []}
            self.last_error = None
            self.persist()

    def client(self):
        if self.client_factory:
            return self.client_factory()
        try:
            from google.oauth2.credentials import Credentials
            from google.auth.transport.requests import AuthorizedSession
        except ImportError:
            raise GoogleError("Run setup.bat and restart Takt to install Google libraries.")
        if not self.data.get("credentials"):
            raise GoogleError("Connect your Google account first.")
        connector = self
        credentials = Credentials.from_authorized_user_info(self.data["credentials"], scopes=SCOPES)
        session = AuthorizedSession(credentials)

        class Client:
            def request(self, method, path, *, params=None, body=None, etag=None):
                try:
                    headers = {"If-Match": etag} if etag else {}
                    response = session.request(method, API + path, params=params, json=body, headers=headers, timeout=25)
                except Exception:
                    raise GoogleError("Google could not be reached or the authorization expired. Check your connection and reconnect if needed.")
                finally:
                    connector.data["credentials"] = json.loads(credentials.to_json())
                    connector.persist()
                if response.status_code >= 400:
                    messages = {
                        401: "Google authorization expired. Disconnect and reconnect your account.",
                        403: "Google denied Calendar access. Enable the Calendar API, check permissions and reconnect if necessary.",
                        404: "A connected Google calendar or event was not found. Reload calendars and check your access.",
                        409: "An event with this ID already exists. Retry sync to recover it.",
                        410: "A Google event was deleted. Retry sync to reconcile it.",
                        412: "Google Calendar changed during sync. Retry to load the latest changes.",
                        429: "Google rate limit reached. Automatic sync will retry later.",
                    }
                    raise GoogleError(messages.get(response.status_code, "Google Calendar returned an error. Retry sync later."), response.status_code)
                return response.json() if response.content else {}

            def close(self):
                session.close()

        return Client()

    @staticmethod
    def list_all(client, path, params=None):
        params = dict(params or {})
        result = []
        while True:
            response = client.request("GET", path, params=params)
            result.extend(response.get("items", []))
            if not response.get("nextPageToken"):
                return result
            params["pageToken"] = response["nextPageToken"]

    def refresh_calendars(self):
        with self.lock:
            client = self.client()
            try:
                items = self.list_all(client, "users/me/calendarList", {"maxResults": 250})
                self.data["calendars"] = [{"id": c["id"], "title": c.get("summary", "Calendar"),
                                            "primary": c.get("primary", False), "access_role": c.get("accessRole"),
                                            "timezone": c.get("timeZone", "Asia/Shanghai")}
                                           for c in items if not c.get("deleted")]
                self.persist()
                self.last_error = None
                return self.status()
            finally:
                client.close()

    def set_options(self, selected_ids, enabled, auto_sync, mirror_sources=True):
        if not isinstance(selected_ids, list) or len(selected_ids) > 20 or any(not isinstance(x, str) for x in selected_ids):
            raise ValidationError("Select up to 20 source calendars.")
        if type(enabled) is not bool or type(auto_sync) is not bool or type(mirror_sources) is not bool:
            raise ValidationError("Sync options must be boolean values.")
        with self.lock:
            if not self.data.get("credentials"):
                raise ValidationError("Connect Google first.")
            known = {c["id"] for c in self.data.get("calendars", [])}
            if any(x not in known or x == self.data.get("calendar_id") for x in selected_ids):
                raise ValidationError("Reload calendars and select valid source calendars, excluding the Takt output calendar.")
            if enabled and not selected_ids:
                raise ValidationError("Select at least one calendar whose availability Takt should respect.")
            if enabled and self.store.get().get("demo_name"):
                raise ValidationError("Select Use this plan to keep these tasks and leave demo mode before enabling live sync.")
            self.data.update(selected_ids=list(dict.fromkeys(selected_ids)), enabled=enabled, auto_sync=auto_sync, mirror_sources=mirror_sources)
            self.last_error = None
            self.persist()

    def disconnect(self):
        with self.lock:
            saved = self.data.get("credentials", {})
            if saved:
                try:
                    import requests
                    response = requests.post("https://oauth2.googleapis.com/revoke", data={"token": saved.get("refresh_token") or saved.get("token")}, timeout=20)
                    if response.status_code not in (200, 400):
                        raise GoogleError("Google could not revoke access. Try again or revoke Takt in your Google account settings.")
                except GoogleError:
                    raise
                except Exception:
                    raise GoogleError("Could not contact Google to revoke access. Try again when online.")
            self.data = {"client": self.data.get("client"), "owner": self.data["owner"], "links": {}}
            self.pending.clear()
            self.persist()
            self.last_error = None
            doc = self.store.get()
            self.store.update_google(doc["revision"], [], {})

    def ensure_output(self, client):
        if self.data.get("calendar_id"):
            return self.data["calendar_id"]
        marker = "Takt managed calendar: " + self.data["owner"]
        # Recover after a process exit between calendar creation and persistence.
        existing = self.list_all(client, "users/me/calendarList", {"maxResults": 250})
        calendar = next((c for c in existing if c.get("description") == marker), None)
        if not calendar:
            calendar = client.request("POST", "calendars", body={"summary": "Takt", "description": marker, "timeZone": "Asia/Shanghai"})
        cid = calendar["id"]
        encoded = base64.b64encode(cid.encode()).decode().rstrip("=")
        self.data.update(calendar_id=cid, calendar_url="https://calendar.google.com/calendar/u/0/r?cid=" + quote(encoded))
        self.persist()
        return cid

    def adopt_orphans(self, managed):
        """Restore link metadata for tagged blocks after reconnect or a crash."""
        for event in managed:
            props = event.get("extendedProperties", {}).get("private", {})
            tid = props.get("takt_task")
            if props.get("takt_owner") != self.data["owner"] or not tid or event.get("status") == "cancelled":
                continue
            existing = self.data["links"].get(tid)
            if existing and existing["event_id"] != event["id"]:
                raise GoogleError("Multiple Takt blocks refer to the same task. Remove the extra block in Google before syncing.")
            if not existing:
                self.data["links"][tid] = {"event_id": event["id"],
                                          "start": google_time(event["start"]).isoformat(timespec="minutes"),
                                          "end": google_time(event["end"]).isoformat(timespec="minutes"), "pending": False}

    def fetch_inputs(self, client, doc, output):
        start = datetime.fromisoformat(doc["settings"]["start_date"]).replace(tzinfo=MOSCOW)
        end = start + timedelta(days=doc["settings"]["horizon_days"])
        padding = timedelta(days=max(activity_gaps(planning_document(doc)["tasks"]).values(), default=1))
        params = {"timeMin": (start - padding).isoformat(), "timeMax": (end + padding).isoformat(), "singleEvents": "true", "maxResults": 2500}
        external = []
        calendars = {c["id"]: c for c in self.data.get("calendars", [])}
        for cid in self.data.get("selected_ids", []):
            meta = calendars.get(cid)
            if not meta:
                raise GoogleError("A selected calendar is no longer available. Reload calendars before syncing.")
            if meta["access_role"] == "freeBusyReader":
                response = client.request("POST", "freeBusy", body={"timeMin": params["timeMin"], "timeMax": params["timeMax"], "items": [{"id": cid}]})
                item = response.get("calendars", {}).get(cid)
                if item is None or item.get("errors"):
                    raise GoogleError("Google could not read availability for a selected calendar. Sync stopped before publishing.")
                events = [{"id": f"busy-{i}", "start": {"dateTime": b["start"]}, "end": {"dateTime": b["end"]}}
                          for i, b in enumerate(item.get("busy", []))]
            else:
                events = self.list_all(client, f"calendars/{quote(cid, safe='')}/events", params)
            for event in events:
                value = busy_event(event, cid, meta["timezone"])
                if value:
                    external.append(value)
        # Read all output events, including moved blocks outside this horizon.
        managed = self.list_all(client, f"calendars/{quote(output, safe='')}/events", {"showDeleted": "true", "singleEvents": "true", "maxResults": 2500})
        for event in managed:
            owner = event.get("extendedProperties", {}).get("private", {}).get("takt_owner")
            if owner != self.data["owner"] and event.get("start"):
                value = busy_event(event, output, "Asia/Shanghai")
                if value and value["start"] < end.replace(tzinfo=None).isoformat() and value["end"] > start.replace(tzinfo=None).isoformat():
                    external.append(value)
        return sorted(external, key=lambda e: e["id"]), managed

    def reconcile(self, doc, managed):
        remote = {e["id"]: e for e in managed}
        patches = {}
        # Reconnect/crash recovery: recover links from our private ownership tags.
        self.adopt_orphans(managed)
        for task in doc["tasks"]:
            link = self.data["links"].get(task["id"])
            if not link or task["status"] == "done":
                continue
            event = remote.get(link["event_id"])
            if not event and link.get("pending"):
                continue
            if not event or event.get("status") == "cancelled":
                patches[task["id"]] = {"paused": True, "pinned_start": None}
                continue
            start, end = google_time(event.get("start", {})), google_time(event.get("end", {}))
            if start.isoformat(timespec="minutes") != link["start"] or end.isoformat(timespec="minutes") != link["end"]:
                minutes = (end - start).total_seconds() / 60
                if start.minute % 15 or start.second or start.microsecond or not 15 <= minutes <= 720 or minutes % 15:
                    raise GoogleError(f'“{task["title"]}” was moved to a time outside the 15-minute grid. Adjust its Google block to 15-minute increments and retry.')
                patches[task["id"]] = {"pinned_start": start.isoformat(timespec="minutes"), "duration_min": int(minutes), "paused": False}
        return patches

    def build_plan(self, revision=None):
        with self.lock:
            doc = self.store.get()
            if revision is not None and revision != doc["revision"]:
                raise ConflictError("Data changed. Refresh the page.")
            if doc.get("demo_name"):
                # Demo is a normal local planning mode, not a Google failure.
                # An enabled connection must not prevent trying the solver.
                if self.last_error and self.last_error.startswith("Live sync is paused for demo"):
                    self.last_error = None
                model = planning_document(doc)
                return self.store.save_plan(doc["revision"], solve(model, time_limit=5.0 if model["settings"]["horizon_days"] > 14 else 2.0,
                                                                  node_limit=150000 if model["settings"]["horizon_days"] > 14 else 60000))
            if not self.data.get("enabled"):
                model = planning_document(doc)
                return self.store.save_plan(doc["revision"], solve(model))
            client = self.client()
            try:
                if not self.data.get("selected_ids"):
                    raise GoogleError("Select source calendars before syncing.")
                output = self.ensure_output(client)
                external, managed = self.fetch_inputs(client, doc, output)
                doc = self.store.update_google(doc["revision"], external, self.reconcile(planning_document(doc), managed))
                model = planning_document(doc)
                plan = solve(model, time_limit=5.0 if model["settings"]["horizon_days"] > 14 else 2.0,
                             node_limit=150000 if model["settings"]["horizon_days"] > 14 else 60000)
                doc = self.store.save_plan(doc["revision"], plan)
                result = self.publish(client, doc, managed, output)
                mirrored = self.publish_fixed(client, doc, managed, output)
                result = {key: result[key] + mirrored[key] for key in result}
                self.data.update(last_sync=local_now().isoformat(timespec="seconds"), last_result=result)
                self.last_error = None
                self.persist()
                return doc
            except (GoogleError, ConflictError, ValidationError) as exc:
                self.last_error = str(exc)
                raise
            finally:
                client.close()

    def publish(self, client, doc, managed, output):
        """Idempotent writes; only our tagged events, guarded by remote etags."""
        base = f"calendars/{quote(output, safe='')}/events"
        remote = {e["id"]: e for e in managed}
        wanted = {b["task_id"]: b for b in doc["plan"]["blocks"]}
        tasks = {t["id"]: t for t in planning_document(doc)["tasks"]}
        result = {"created": 0, "updated": 0, "removed": 0, "unchanged": 0}
        # Local edits cannot race a publish and leave an invalid new schedule.
        with self.store.lock:
            if self.store.get()["revision"] != doc["revision"]:
                raise ConflictError("Tasks changed before Google publishing. Rebuild the plan.")
            # Remove obsolete blocks first, retaining historical completed blocks.
            for tid, link in list(self.data["links"].items()):
                if tid in wanted:
                    continue
                event = remote.get(link["event_id"])
                if event and event.get("status") != "cancelled":
                    owned = event.get("extendedProperties", {}).get("private", {}).get("takt_owner") == self.data["owner"]
                    historical = tid in tasks and tasks[tid]["status"] == "done" and google_time(event["end"]) <= local_now()
                    if not owned:
                        raise GoogleError("An output event lost its Takt ownership tag. Sync stopped to preserve the event.")
                    if not historical:
                        try:
                            client.request("DELETE", base + "/" + quote(event["id"], safe=""), etag=event.get("etag"), params={"sendUpdates": "none"})
                            result["removed"] += 1
                        except GoogleError as exc:
                            if exc.status not in (404, 410):
                                raise
                del self.data["links"][tid]
                self.persist()
            for tid, block in wanted.items():
                link = self.data["links"].get(tid)
                if not link:
                    # Random ID is persisted BEFORE insert, allowing recovery after
                    # an interrupted HTTP response without creating duplicate events.
                    eid = "takt" + secrets.token_hex(16)
                    link = {"event_id": eid, "start": block["start"], "end": block["end"], "pending": True}
                    self.data["links"][tid] = link
                    self.persist()
                event = remote.get(link["event_id"])
                properties = {"takt_owner": self.data["owner"], "takt_task": tid}
                payload = {"summary": block["title"], "description": "Scheduled by Takt. Mark completion in Takt.\n\n" + "\n".join(block["reasons"]),
                           "start": {"dateTime": moment(block["start"]).replace(tzinfo=MOSCOW).isoformat(), "timeZone": "Asia/Shanghai"},
                           "end": {"dateTime": moment(block["end"]).replace(tzinfo=MOSCOW).isoformat(), "timeZone": "Asia/Shanghai"},
                           "transparency": "opaque", "extendedProperties": {"private": properties}}
                if event and event.get("status") != "cancelled":
                    if event.get("extendedProperties", {}).get("private", {}).get("takt_owner") != self.data["owner"]:
                        raise GoogleError("A managed block has a different owner tag. Sync stopped.")
                    same = (google_time(event["start"]).isoformat(timespec="minutes") == block["start"] and
                            google_time(event["end"]).isoformat(timespec="minutes") == block["end"] and event.get("summary") == block["title"])
                    if same:
                        result["unchanged"] += 1
                    else:
                        # Preserve other fields and use If-Match to avoid overwriting
                        # a manual Google edit made after the read phase.
                        payload = {**event, **payload}
                        client.request("PUT", base + "/" + quote(event["id"], safe=""), body=payload, etag=event.get("etag"), params={"sendUpdates": "none"})
                        result["updated"] += 1
                else:
                    if event and event.get("status") == "cancelled":
                        raise GoogleError("A block was deleted during sync. Retry to reconcile the deletion.")
                    try:
                        client.request("POST", base, body={"id": link["event_id"], **payload}, params={"sendUpdates": "none"})
                    except GoogleError as exc:
                        if exc.status != 409:
                            raise
                        recovered = client.request("GET", base + "/" + quote(link["event_id"], safe=""))
                        if recovered.get("extendedProperties", {}).get("private", {}).get("takt_owner") != self.data["owner"]:
                            raise GoogleError("An event ID collision prevented publishing.")
                    result["created"] += 1
                link.update(start=block["start"], end=block["end"], pending=False)
                self.persist()
        return result

    def publish_fixed(self, client, doc, managed, output):
        """Mirror commitments/routines into the same output calendar, never back
        into their source. Private IDs separate these copies from flexible tasks.
        """
        model = planning_document(doc)
        start = doc["settings"]["start_date"] + "T00:00"
        end = (datetime.fromisoformat(start) + timedelta(days=doc["settings"]["horizon_days"])).isoformat(timespec="minutes")
        desired = {e["id"]: e for e in model["events"] if e["start"] < end and e["end"] > start}
        if not self.data.get("mirror_sources", True):
            desired = {}
        base = f"calendars/{quote(output, safe='')}/events"
        links = self.data.setdefault("fixed_links", {})
        remote = {e["id"]: e for e in managed}
        result = {"created": 0, "updated": 0, "removed": 0, "unchanged": 0}
        for event in managed:
            props = event.get("extendedProperties", {}).get("private", {})
            key = props.get("takt_fixed")
            if key and props.get("takt_owner") == self.data["owner"] and event.get("status") != "cancelled":
                if key in links and links[key] != event["id"]:
                    raise GoogleError("A source commitment has duplicate Takt copies. Remove the extra copy and retry.")
                links[key] = event["id"]
        with self.store.lock:
            if self.store.get()["revision"] != doc["revision"]:
                raise ConflictError("The plan changed before copying calendar commitments. Retry sync.")
            for key, eid in list(links.items()):
                event = remote.get(eid)
                if key in desired:
                    continue
                if event and event.get("status") != "cancelled":
                    props = event.get("extendedProperties", {}).get("private", {})
                    if props.get("takt_owner") != self.data["owner"] or props.get("takt_fixed") != key:
                        raise GoogleError("A copied commitment lost its ownership tag. Sync stopped.")
                    if google_time(event["end"]) < local_now():
                        continue
                    try:
                        client.request("DELETE", base + "/" + quote(eid, safe=""), etag=event.get("etag"), params={"sendUpdates": "none"})
                        result["removed"] += 1
                    except GoogleError as exc:
                        if exc.status not in (404, 410):
                            raise
                del links[key]
                self.persist()
            for key, event in desired.items():
                eid = links.get(key)
                old = remote.get(eid)
                if not eid or old and old.get("status") == "cancelled":
                    eid = "takt" + secrets.token_hex(16)
                    links[key] = eid
                    self.persist()
                    old = None
                body = {"summary": event["title"], "description": "Takt commitment copy. Edit the source calendar or the habit in Takt to change this routine.",
                        "start": {"dateTime": moment(event["start"]).replace(tzinfo=MOSCOW).isoformat(), "timeZone": "Asia/Shanghai"},
                        "end": {"dateTime": moment(event["end"]).replace(tzinfo=MOSCOW).isoformat(), "timeZone": "Asia/Shanghai"},
                        "extendedProperties": {"private": {"takt_owner": self.data["owner"], "takt_fixed": key}}, "transparency": "opaque"}
                if old:
                    props = old.get("extendedProperties", {}).get("private", {})
                    if props.get("takt_owner") != self.data["owner"] or props.get("takt_fixed") != key:
                        raise GoogleError("A commitment copy is owned by another application. Sync stopped.")
                    if old.get("summary") == body["summary"] and google_time(old["start"]).isoformat(timespec="minutes") == event["start"] and google_time(old["end"]).isoformat(timespec="minutes") == event["end"]:
                        result["unchanged"] += 1
                    else:
                        client.request("PUT", base + "/" + quote(eid, safe=""), body={**old, **body}, etag=old.get("etag"), params={"sendUpdates": "none"})
                        result["updated"] += 1
                else:
                    try:
                        client.request("POST", base, body={"id": eid, **body}, params={"sendUpdates": "none"})
                    except GoogleError as exc:
                        if exc.status != 409:
                            raise
                        recovered = client.request("GET", base + "/" + quote(eid, safe=""))
                        if recovered.get("extendedProperties", {}).get("private", {}).get("takt_fixed") != key:
                            raise GoogleError("A commitment event ID collision prevented publishing.")
                    result["created"] += 1
        return result

    def start(self):
        def worker():
            while not self.stop_event.wait(SYNC_SECONDS):
                if self.data.get("enabled") and self.data.get("auto_sync", True):
                    try:
                        self.build_plan()
                    except Exception:
                        if not self.last_error:
                            self.last_error = "Automatic Google sync failed. Try Sync now."
        self.thread = threading.Thread(target=worker, daemon=True, name="takt-google-sync")
        self.thread.start()

    def stop(self):
        self.stop_event.set()
