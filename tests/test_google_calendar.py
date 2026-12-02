"""Integration contract tests with a stateful Google Calendar API double.

These do not authorize a real account and cannot touch personal calendars.
"""
import copy
from datetime import datetime, timedelta
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from urllib.parse import parse_qs, unquote, urlparse
from unittest.mock import patch

from planner.google_calendar import GoogleCalendar, GoogleError, SecretFile, busy_event, google_time
from planner.models import ValidationError
from planner.storage import ConflictError, Store


def at(hour, minute=0):
    return f"2030-01-07T{hour:02}:{minute:02}"


def remote(eid, start, end, **extra):
    return {"id": eid, "summary": eid, "start": {"dateTime": start + ":00+08:00"},
            "end": {"dateTime": end + ":00+08:00"}, "etag": '"1"', **extra}


class MemoryVault:
    def __init__(self):
        self.value = {}

    def load(self):
        return copy.deepcopy(self.value)

    def save(self, value):
        self.value = copy.deepcopy(value)


class FakeGoogle:
    def __init__(self):
        self.calendars = [{"id": "primary", "summary": "Personal", "primary": True,
                           "accessRole": "owner", "timeZone": "Asia/Shanghai"}]
        self.events = {"primary": {}, "out": {}}
        self.writes = []
        self.fail_read = False
        self.lose_insert_response = False
        self.reject_update = False
        self.freebusy_error = False

    def close(self):
        pass

    def request(self, method, path, *, params=None, body=None, etag=None):
        if method == "GET" and path == "users/me/calendarList":
            return {"items": copy.deepcopy(self.calendars)}
        if method == "POST" and path == "calendars":
            item = {"id": "out", **body, "accessRole": "owner"}
            self.calendars.append(item)
            self.writes.append((method, path))
            return copy.deepcopy(item)
        if method == "POST" and path == "freeBusy":
            return {"calendars": {"primary": {"errors": [{"reason": "internalError"}]} if self.freebusy_error else
                                  {"busy": [{"start": at(9) + ":00+08:00", "end": at(10) + ":00+08:00"}]}}}
        parts = path.split("/")
        if len(parts) < 3:
            raise AssertionError((method, path))
        cid = unquote(parts[1])
        if method == "GET" and len(parts) == 3:
            if cid == "primary" and self.fail_read:
                raise GoogleError("Unavailable calendar", 403)
            return {"items": copy.deepcopy(list(self.events[cid].values()))}
        eid = unquote(parts[3]) if len(parts) > 3 else None
        if method == "GET":
            if eid not in self.events[cid]:
                raise GoogleError("Missing event", 404)
            return copy.deepcopy(self.events[cid][eid])
        self.writes.append((method, path))
        if method == "POST":
            eid = body["id"]
            if eid in self.events[cid]:
                raise GoogleError("Duplicate", 409)
            self.events[cid][eid] = {**copy.deepcopy(body), "etag": '"1"'}
            if self.lose_insert_response:
                self.lose_insert_response = False
                raise GoogleError("Response lost after successful insert")
            return copy.deepcopy(self.events[cid][eid])
        if method == "PUT":
            if self.reject_update or etag != self.events[cid][eid]["etag"]:
                raise GoogleError("Concurrent edit", 412)
            self.events[cid][eid] = {**copy.deepcopy(body), "etag": '"2"'}
            return copy.deepcopy(self.events[cid][eid])
        if method == "DELETE":
            if etag != self.events[cid][eid]["etag"]:
                raise GoogleError("Concurrent deletion", 412)
            self.events[cid][eid] = {"id": eid, "status": "cancelled"}
            return {}
        raise AssertionError((method, path))


class GoogleSyncTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / "test.sqlite3")
        self.api = FakeGoogle()
        self.vault = MemoryVault()
        self.google = GoogleCalendar(self.store, self.vault, lambda: self.api)
        d = self.store.get()

        def setup(doc):
            doc.update(demo_name=None, tasks=[{
                "id": "task", "title": "Study", "duration_min": 60, "priority": 2,
                "mandatory": True, "dependencies": [], "deadline": at(13), "status": "todo",
            }], events=[], plan=None)
            doc["settings"].update(start_date="2030-01-07", horizon_days=1, work_start="09:00", work_end="13:00", lunch_enabled=False, break_min=0)
            return doc

        self.store.change(d["revision"], setup)
        self.google.data["credentials"] = {"token": "FAKE-ACCESS", "refresh_token": "FAKE-REFRESH"}
        self.google.refresh_calendars()
        self.google.set_options(["primary"], True, True, mirror_sources=False)

    def tearDown(self):
        self.temp.cleanup()

    def change_task(self, **patch):
        doc = self.store.get()
        def change(d):
            d["tasks"][0].update(patch)
            return d
        self.store.change(doc["revision"], change)

    def own_event(self):
        link = self.google.data["links"]["task"]
        return self.api.events["out"][link["event_id"]]

    def test_reads_availability_and_writes_only_output_calendar(self):
        self.api.events["primary"]["meeting"] = remote("meeting", at(9), at(10))
        state = self.google.build_plan()
        self.assertEqual(state["plan"]["blocks"][0]["start"], at(10))
        self.assertEqual(len(state["google_events"]), 1)
        self.assertEqual(self.own_event()["start"]["dateTime"], at(10) + ":00+08:00")
        self.assertFalse(any("primary/events" in path for _, path in self.api.writes))

    def test_repeated_sync_is_idempotent_and_preserves_event_id(self):
        self.google.build_plan()
        eid = self.own_event()["id"]
        self.google.build_plan()
        self.assertEqual(self.own_event()["id"], eid)
        self.assertEqual(sum(m == "POST" and p.endswith("/events") for m, p in self.api.writes), 1)
        self.assertEqual(self.google.data["last_result"]["unchanged"], 1)

    def test_new_meeting_replans_and_updates_same_google_event(self):
        self.google.build_plan()
        eid = self.own_event()["id"]
        self.api.events["primary"]["meeting"] = remote("meeting", at(9), at(10))
        self.google.build_plan()
        self.assertEqual(self.own_event()["id"], eid)
        self.assertEqual(self.own_event()["start"]["dateTime"], at(10) + ":00+08:00")
        self.assertEqual(self.google.data["last_result"]["updated"], 1)

    def test_manual_move_and_resize_pin_time_and_duration(self):
        self.google.build_plan()
        event = self.own_event()
        event["start"] = {"dateTime": at(11) + ":00+08:00"}
        event["end"] = {"dateTime": at(12, 30) + ":00+08:00"}
        state = self.google.build_plan()
        self.assertEqual(state["tasks"][0]["pinned_start"], at(11))
        self.assertEqual(state["tasks"][0]["duration_min"], 90)
        self.assertEqual(state["plan"]["blocks"][0]["start"], at(11))

    def test_remote_deletion_pauses_without_completion_and_resume_gets_new_id(self):
        self.google.build_plan()
        old = self.own_event()["id"]
        self.api.events["out"][old] = {"id": old, "status": "cancelled"}
        state = self.google.build_plan()
        self.assertTrue(state["tasks"][0]["paused"])
        self.assertEqual(state["tasks"][0]["status"], "todo")
        self.assertFalse(state["plan"]["blocks"])
        self.change_task(paused=False)
        self.google.build_plan()
        self.assertNotEqual(self.own_event()["id"], old)

    def test_completing_future_task_removes_managed_block(self):
        self.google.build_plan()
        old = self.own_event()["id"]
        self.change_task(status="done")
        self.google.build_plan()
        self.assertEqual(self.api.events["out"][old]["status"], "cancelled")
        self.assertFalse(self.google.data["links"])

    def test_unmanaged_event_in_output_calendar_blocks_time_and_is_preserved(self):
        self.api.events["out"]["user"] = remote("user", at(9), at(10))
        state = self.google.build_plan()
        self.assertEqual(state["plan"]["blocks"][0]["start"], at(10))
        self.assertEqual(self.api.events["out"]["user"]["summary"], "user")

    def test_failed_source_read_stops_all_event_publishing(self):
        self.google.build_plan()
        old = copy.deepcopy(self.api.events["out"])
        writes = len(self.api.writes)
        self.api.fail_read = True
        with self.assertRaises(GoogleError):
            self.google.build_plan()
        self.assertEqual(self.api.events["out"], old)
        self.assertEqual(len(self.api.writes), writes)
        self.assertIn("Unavailable", self.google.last_error)

    def test_missing_insert_response_recovers_without_duplicates_or_pause(self):
        self.api.lose_insert_response = True
        with self.assertRaises(GoogleError):
            self.google.build_plan()
        self.assertTrue(self.google.data["links"]["task"]["pending"])
        state = self.google.build_plan()
        self.assertFalse(state["tasks"][0]["paused"])
        self.assertEqual(len(self.api.events["out"]), 1)

    def test_failed_insert_before_server_commit_retries_same_id(self):
        original = self.api.request
        def fail(method, path, **kwargs):
            if method == "POST" and path.endswith("/events"):
                raise GoogleError("Offline")
            return original(method, path, **kwargs)
        self.api.request = fail
        with self.assertRaises(GoogleError):
            self.google.build_plan()
        pending_id = self.google.data["links"]["task"]["event_id"]
        self.api.request = original
        self.google.build_plan()
        self.assertEqual(self.own_event()["id"], pending_id)

    def test_etag_conflict_never_overwrites_remote_event(self):
        self.google.build_plan()
        old = copy.deepcopy(self.own_event())
        self.change_task(title="New title")
        self.api.reject_update = True
        with self.assertRaises(GoogleError) as error:
            self.google.build_plan()
        self.assertEqual(error.exception.status, 412)
        self.assertEqual(self.own_event(), old)

    def test_non_grid_manual_move_stops_before_writes(self):
        self.google.build_plan()
        self.own_event()["start"] = {"dateTime": at(10, 7) + ":00+08:00"}
        writes = len(self.api.writes)
        with self.assertRaisesRegex(GoogleError, "15-minute"):
            self.google.build_plan()
        self.assertEqual(len(self.api.writes), writes)

    def test_credentials_are_not_in_public_status(self):
        public = json.dumps(self.google.status())
        self.assertNotIn("FAKE-ACCESS", public)
        self.assertNotIn("FAKE-REFRESH", public)

    def test_account_reconnect_recovers_links_from_ownership_tags(self):
        self.google.build_plan()
        eid = self.own_event()["id"]
        self.google.data["links"] = {}
        self.google.data.pop("calendar_id")
        self.google.build_plan()
        self.assertEqual(self.own_event()["id"], eid)
        self.assertEqual(len(self.api.events["out"]), 1)

    def test_duplicate_managed_task_stops_before_publishing(self):
        self.google.build_plan()
        duplicate = copy.deepcopy(self.own_event())
        duplicate["id"] = "duplicate"
        self.api.events["out"]["duplicate"] = duplicate
        writes = len(self.api.writes)
        with self.assertRaisesRegex(GoogleError, "Multiple Takt blocks"):
            self.google.build_plan()
        self.assertEqual(len(self.api.writes), writes)

    def test_pagination_is_read_to_completion(self):
        class Pages:
            def request(self, method, path, params):
                return {"items": [{"id": "second"}]} if params.get("pageToken") else {"items": [{"id": "first"}], "nextPageToken": "next"}
        self.assertEqual([item['id'] for item in self.google.list_all(Pages(),'events')],['first','second'])

    def test_freebusy_reader_errors_are_not_treated_as_free_time(self):
        self.google.data["calendars"][0]["access_role"] = "freeBusyReader"
        self.api.freebusy_error = True
        with self.assertRaises(GoogleError):
            self.google.build_plan()
        self.assertFalse(self.api.events["out"])
        self.api.freebusy_error = False
        state = self.google.build_plan()
        self.assertEqual(state["plan"]["blocks"][0]["start"], at(10))

    def test_outdated_local_revision_is_rejected_before_network(self):
        with self.assertRaises(ConflictError):
            self.google.build_plan(0)
        self.assertFalse(self.api.writes)

    def test_demo_cannot_be_published(self):
        doc = self.store.get()
        self.store.change(doc["revision"], lambda d: {**d, "demo_name": "study"})
        state = self.google.build_plan()
        self.assertTrue(state["plan"]["blocks"])
        self.assertFalse(self.api.writes)

    def test_whole_calendar_copies_source_commitments_without_duplicates(self):
        self.google.set_options(["primary"], True, True, mirror_sources=True)
        original = remote("lecture", at(9), at(10))
        self.api.events["primary"]["lecture"] = copy.deepcopy(original)
        self.google.build_plan()
        self.assertEqual(len(self.api.events["out"]), 2)
        self.assertEqual(self.api.events["primary"]["lecture"], original)
        self.google.build_plan()
        self.assertEqual(len(self.api.events["out"]), 2)
        self.assertEqual(self.google.data["last_result"]["created"], 0)

    def test_source_edit_updates_its_copy_and_cancel_removes_only_copy(self):
        self.google.set_options(["primary"], True, True, mirror_sources=True)
        self.api.events["primary"]["lecture"] = remote("lecture", at(9), at(10))
        self.google.build_plan()
        copy_id = next(iter(self.google.data["fixed_links"].values()))
        self.api.events["primary"]["lecture"]["summary"] = "Updated class"
        self.google.build_plan()
        self.assertEqual(self.api.events["out"][copy_id]["summary"], "Updated class")
        self.api.events["primary"]["lecture"]["status"] = "cancelled"
        self.google.build_plan()
        self.assertEqual(self.api.events["out"][copy_id]["status"], "cancelled")

    def test_fixed_sleep_is_copied_and_not_read_back_as_manual_task(self):
        from planner.habits import validate_habit
        doc = self.store.get()
        self.store.change(doc["revision"], lambda d: {**d, "habits": [validate_habit({"id": "sleep", "title": "Sleep", "kind": "fixed", "time": "23:00", "duration_min": 480})]})
        self.google.set_options(["primary"], True, True, mirror_sources=True)
        self.google.build_plan()
        self.assertEqual(len(self.google.data["fixed_links"]), 2)
        self.google.build_plan()
        self.assertEqual(self.google.data["last_result"]["created"], 0)


class OAuthAndTimeTests(unittest.TestCase):
    def test_all_day_event_uses_calendar_timezone_and_exclusive_end(self):
        self.assertEqual(google_time({"date": "2030-01-07"}, "America/New_York"), datetime(2030, 1, 7, 13))
        event = {"id": "day", "start": {"date": "2030-01-07"}, "end": {"date": "2030-01-08"}}
        busy = busy_event(event, "calendar", "Asia/Shanghai")
        self.assertEqual(busy["end"], "2030-01-08T00:00")

    def test_cancelled_free_declined_and_working_location_are_ignored(self):
        for patch in ({"status": "cancelled"}, {"transparency": "transparent"}, {"eventType": "workingLocation"},
                      {"attendees": [{"self": True, "responseStatus": "declined"}]}):
            self.assertIsNone(busy_event(remote("e", at(9), at(10), **patch), "c", "Asia/Shanghai"))

    def test_busy_seconds_are_rounded_outward(self):
        event = {"id": "e", "start": {"dateTime": "2030-01-07T09:00:20+03:00"}, "end": {"dateTime": "2030-01-07T10:00:01+03:00"}}
        self.assertEqual(busy_event(event, "c", "Asia/Shanghai")["end"], at(15, 1))

    def test_oauth_state_is_single_use_expiring_and_uses_pkce(self):
        if importlib.util.find_spec("google_auth_oauthlib") is None:
            self.skipTest("Optional Google dependency not installed")
        with tempfile.TemporaryDirectory() as folder:
            google = GoogleCalendar(Store(Path(folder)/"db"), MemoryVault())
            google.configure({"web": {"client_id": "test.apps.googleusercontent.com", "client_secret": "fake-secret", "token_uri": "http://untrusted"}})
            url = google.authorization_url("http://127.0.0.1:8840/oauth/google/callback")
            query = parse_qs(urlparse(url).query)
            self.assertEqual(query["access_type"], ["offline"])
            self.assertEqual(query["code_challenge_method"], ["S256"])
            state = query["state"][0]
            self.assertNotIn("fake-secret", url)
            self.assertEqual(google.data["client"]["web"]["token_uri"], "https://oauth2.googleapis.com/token")
            with self.assertRaises(GoogleError):
                google.callback("wrong-state", "fake-code")
            google.callback(state, "", denied=True)
            with self.assertRaises(GoogleError):
                google.callback(state, "", denied=True)

    def test_desktop_and_service_account_configs_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            google = GoogleCalendar(Store(Path(folder)/"db"), MemoryVault())
            for config in ({"installed": {}}, {"type": "service_account"}, {"web": {"client_id": "bad", "client_secret": "bad"}}):
                with self.assertRaises(ValidationError):
                    google.configure(config)

    def test_oauth_callback_persists_offline_credentials_and_rejects_replay(self):
        if importlib.util.find_spec("google_auth_oauthlib") is None:
            self.skipTest("Optional Google dependency not installed")
        with tempfile.TemporaryDirectory() as folder:
            from planner.google_calendar import SCOPES
            google = GoogleCalendar(Store(Path(folder)/"db"), MemoryVault())
            google.configure({"web": {"client_id": "test.apps.googleusercontent.com", "client_secret": "fake-secret"}})
            url = google.authorization_url("http://127.0.0.1:8840/oauth/google/callback")
            state = parse_qs(urlparse(url).query)["state"][0]
            flow = google.pending[state][0]
            flow.oauth2session.token = {"access_token": "FAKE-ACCESS", "refresh_token": "FAKE-REFRESH", "token_type": "Bearer", "scope": " ".join(SCOPES), "expires_in": 3600, "expires_at": time.time() + 3600}
            with patch.object(flow, "fetch_token") as exchange:
                google.callback(state, "FAKE-CODE")
                exchange.assert_called_once_with(code="FAKE-CODE")
            self.assertTrue(google.status()["connected"])
            self.assertFalse(google.status()["enabled"])
            self.assertEqual(google.vault.value["credentials"]["refresh_token"], "FAKE-REFRESH")
            with self.assertRaises(GoogleError):
                google.callback(state, "FAKE-CODE")

    def test_local_credential_file_roundtrip_is_not_plaintext_on_windows(self):
        with tempfile.TemporaryDirectory() as folder:
            vault = SecretFile(Path(folder)/"db")
            vault.path = Path(folder)/"connection.json"
            value = {"refresh_token": "FAKE-SENSITIVE-TOKEN"}
            vault.save(value)
            self.assertEqual(vault.load(), value)
            if os.name == "nt":
                self.assertNotIn("FAKE-SENSITIVE-TOKEN", vault.path.read_text())


if __name__ == "__main__":
    unittest.main()
