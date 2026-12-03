from io import BytesIO
import json
from pathlib import Path
import tempfile
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app import make_server
from planner.inbox_extraction import DeepSeekExtractor, ExtractionError, normalize_facts, read_key, route_preview
from planner.storage import Store


class StubDeepSeek:
    def __init__(self):
        self.messages = []

    def open(self, request, timeout):
        payload = json.loads(request.data)
        self.messages.append(json.loads(payload["messages"][1]["content"]))
        content = {"actionable": True, "next_action": "Submit draft", "duration_minutes": 45,
                   "deadline": "2027-01-05T19:00", "priority": 3, "done_now": True}
        return BytesIO(json.dumps({"choices": [{"finish_reason": "stop",
            "message": {"content": json.dumps(content)}}]}).encode())


class ExtractionTests(unittest.TestCase):
    def test_unknown_values_stay_unknown_and_dates_are_validated(self):
        facts = normalize_facts({"actionable": True, "next_action": "Discuss draft",
                                "duration_minutes": True, "deadline": "2027-02-30",
                                "done_now": True, "group": "done"})
        route, missing = route_preview(facts)
        self.assertIsNone(facts["minutes"])
        self.assertEqual(facts["deadline"], "")
        self.assertEqual(route["group"], "next")
        self.assertIn("Enter an estimated duration.", missing)
        self.assertNotIn("done_now", facts)
        self.assertNotIn("group", facts)

    def test_booked_time_can_use_explicit_duration(self):
        facts = normalize_facts({"actionable": True, "fixed_commitment": True,
                                "start": "2027-01-05T23:30", "duration_minutes": 60})
        self.assertEqual(facts["end"], "2027-01-06T00:30")
        self.assertEqual(route_preview(facts)[0]["group"], "calendar")

    def test_key_file_is_reread_after_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "key.txt"
            path.write_text('[provider]\nexperimental_bearer_token = "test-token"\n', encoding="utf-8")
            self.assertEqual(read_key(path), "test-token")
            client = DeepSeekExtractor(key_file=path)
            client.opener = StubDeepSeek()
            path.write_text("replacement-token", encoding="utf-8")
            result = client.extract("Submit draft")
            self.assertEqual(result["route"]["group"], "next")
            path.write_text("invalid credential with spaces", encoding="utf-8")
            with self.assertRaises(ExtractionError):
                client.extract("Submit draft")

    def test_private_extraction_only_previews_and_public_demo_cannot_use_key(self):
        for demo in (False, True):
            with self.subTest(demo=demo), tempfile.TemporaryDirectory() as tmp:
                client = DeepSeekExtractor("test-token")
                client.opener = StubDeepSeek()
                with make_server(Store(Path(tmp) / "takt.sqlite3"), 0, public_demo=demo, inbox_extractor=client) as server:
                    thread = Thread(target=server.serve_forever, daemon=True)
                    thread.start()
                    origin = f"http://127.0.0.1:{server.server_port}"

                    def call(path, body=None, token=""):
                        headers = {"Content-Type": "application/json", "X-Takt-Token": token}
                        data = json.dumps(body).encode() if body is not None else None
                        try:
                            response = urlopen(Request(origin + path, data=data, headers=headers), timeout=5)
                        except HTTPError as error:
                            response = error
                        with response:
                            return response.code, json.load(response)

                    try:
                        _, initial = call("/api/state")
                        self.assertIs(initial["inbox_extraction"], not demo)
                        token = initial["csrf_token"]
                        status, saved = call("/api/board/capture", {"text": "Submit draft", "revision": initial["revision"]}, token)
                        self.assertEqual(status, 200)
                        card = saved["inbox"][-1]
                        status, result = call("/api/board/extract", {"id": card["id"]}, token)
                        self.assertEqual(status, 503 if demo else 200)
                        if not demo:
                            self.assertEqual(result["route"]["group"], "next")
                            self.assertEqual(result["facts"]["minutes"], 45)
                            self.assertEqual(client.opener.messages[0]["note"], "Submit draft")
                            self.assertEqual(set(client.opener.messages[0]), {"note", "local_date", "time_zone"})
                            self.assertNotIn("priority", result["facts"])
                            _, afterward = call("/api/state")
                            self.assertEqual(afterward["revision"], saved["revision"])
                            self.assertEqual(afterward["board"]["cards"][card["id"]]["group"], "inbox")
                            status, confirmed = call("/api/board/route",
                                {"revision": afterward["revision"], "id": card["id"], "facts": result["facts"]}, token)
                            self.assertEqual(status, 200)
                            self.assertEqual(confirmed["board"]["cards"][card["id"]]["group"], "next")
                        else:
                            self.assertEqual(client.opener.messages, [])
                    finally:
                        server.shutdown()
                        thread.join()
