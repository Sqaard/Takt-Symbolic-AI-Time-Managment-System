import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app import export_ical, make_server
from planner.storage import Store


class ApplicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.path=Path(cls.temp.name)/"test.sqlite3"
        cls.store=Store(cls.path)
        cls.server=make_server(cls.store,0)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
        cls.base=f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close();cls.thread.join();cls.temp.cleanup()

    def request(self,path,body=None,token=None):
        headers={}
        if body is not None:
            headers={"Content-Type":"application/json","X-Takt-Token":token or "bad"}
        req=Request(self.base+path,data=json.dumps(body).encode() if body is not None else None,headers=headers)
        try:
            response=urlopen(req,timeout=10)
        except HTTPError as error:
            response=error
        with response:
            raw=response.read()
            return response.status,json.loads(raw) if response.headers["Content-Type"].startswith("application/json") else raw

    def test_state_and_static_resources(self):
        status,state=self.request('/api/state');self.assertEqual(status,200);self.assertIn('csrf_token',state);self.assertEqual(state['settings']['timezone'],'Asia/Shanghai')
        for path in ('/','/app.js','/style.css','/favicon.svg','/google-setup','/knowledge-graph.js','/knowledge-graph.css','/calendar-fields.js','/calendar-fields.css'):
            self.assertEqual(self.request(path)[0],200)
        self.assertEqual(self.request('/../app.py')[0],404)

    def test_google_setup_is_available_and_secrets_are_not_public(self):
        _,state=self.request('/api/state')
        self.assertFalse(state['google']['connected'])
        self.assertIn('/oauth/google/callback',state['google']['redirect_uri'])
        self.assertNotIn('credentials',state['google'])
        self.assertNotIn('client_secret',state['google'])
        status,response=self.request('/api/google/configure',{'client_config':{'type':'service_account'}},state['csrf_token'])
        self.assertEqual(status,400)
        self.assertIn('Web application',response['error'])
        self.assertEqual(self.request('/api/google/sync',{'revision':state['revision']},state['csrf_token'])[0],400)

    def test_port_cannot_be_shared_with_another_server(self):
        with self.assertRaises(OSError):
            other=make_server(self.store,self.server.server_port)
            other.server_close()

    def test_invalid_write_does_not_modify_data(self):
        _,state=self.request('/api/state')
        self.assertEqual(self.request('/api/clear',{'revision':state['revision']})[0],403)
        self.assertEqual(self.store.get()['revision'],state['revision'])

    def test_habit_creation_completion_backup_and_delete(self):
        _,state=self.request('/api/state');token=state['csrf_token']
        habit={'id':'test-habit','title':'Reading habit','kind':'flexible','sessions_per_week':2,'duration_min':30}
        status,state=self.request('/api/habits/save',{'revision':state['revision'],'item':habit},token)
        self.assertEqual(status,200)
        self.assertTrue(state['habit_tasks'])
        tid=state['habit_tasks'][0]['id']
        status,state=self.request('/api/habit-session',{'revision':state['revision'],'id':tid,'patch':{'status':'done'}},token)
        self.assertEqual(status,200)
        self.assertEqual(next(t for t in state['habit_tasks'] if t['id']==tid)['status'],'done')
        _,backup=self.request('/api/export.json')
        self.assertTrue(backup['habits'])
        self.assertIn(tid,backup['habit_overrides'])
        status,state=self.request('/api/habits/delete',{'revision':state['revision'],'id':'test-habit'},token)
        self.assertEqual(status,200)
        self.assertFalse(state['habits'])
        self.assertFalse(state['habit_tasks'])

    def test_use_demo_plan_keeps_tasks_without_reset(self):
        doc=self.store.get()
        self.store.change(doc['revision'],lambda d:{**d,'demo_name':'study'})
        _,state=self.request('/api/state');ids={t['id'] for t in state['tasks']}
        status,updated=self.request('/api/use-plan',{'revision':state['revision']},state['csrf_token'])
        self.assertEqual(status,200)
        self.assertIsNone(updated['demo_name'])
        self.assertEqual({t['id'] for t in updated['tasks']},ids)

    def test_calendar_navigation_keeps_demo_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            server = make_server(Store(Path(directory) / "calendar.sqlite3"), 0, public_demo=True)
            with server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    endpoint = f"http://127.0.0.1:{server.server_port}"
                    with urlopen(endpoint + "/api/state", timeout=10) as response:
                        original = json.load(response)
                    request = Request(endpoint + "/api/calendar/view",
                                      data=json.dumps({"revision": original["revision"], "horizon_days": 14}).encode(),
                                      headers={"Content-Type": "application/json", "X-Takt-Token": original["csrf_token"]})
                    with urlopen(request, timeout=10) as response:
                        changed = json.load(response)
                    self.assertEqual(changed["settings"]["horizon_days"], 14)
                    self.assertEqual(changed["demo_name"], original["demo_name"])
                    self.assertEqual(changed["tasks"], original["tasks"])
                finally:
                    server.shutdown()
                    thread.join()

    def test_inbox_highlight_review_and_task_clarification(self):
        _,state=self.request('/api/state');token=state['csrf_token']
        previous_notes = len(state['inbox'])
        status,state=self.request('/api/inbox/save',{'revision':state['revision'],'item':{'text':'Think about the report','state':'open'}},token)
        self.assertEqual(status, 200)
        self.assertEqual(len(state['inbox']), previous_notes + 1)
        inbox_id = next(note['id'] for note in state['inbox'] if note['text'] == 'Think about the report')
        task_id=state['tasks'][0]['id']
        status,state=self.request('/api/highlight',{'revision':state['revision'],'date':state['server_now'][:10],'task_id':task_id},token)
        self.assertEqual(status,200);self.assertEqual(state['daily_highlights'][state['server_now'][:10]],task_id)
        status,state=self.request('/api/review',{'revision':state['revision'],'kind':'daily','notes':'Checked next actions'},token)
        self.assertEqual(status,200);self.assertEqual(state['reviews'][-1]['notes'],'Checked next actions')
        status,state=self.request('/api/inbox/save',{'revision':state['revision'],'item':{'id':inbox_id,'text':'Think about the report','state':'clarified','notes':'Next action captured'}},token)
        self.assertEqual(status, 200)
        self.assertEqual(next(note['state'] for note in state['inbox'] if note['id'] == inbox_id), 'clarified')

    def test_inbox_conversion_saves_task_and_note_in_one_change(self):
        _, state = self.request("/api/state")
        token = state["csrf_token"]
        status, state = self.request("/api/inbox/save", {
            "revision": state["revision"], "item": {"text": "Report for Friday"}
        }, token)
        self.assertEqual(status, 200)
        note_id = next(note["id"] for note in state["inbox"] if note["text"] == "Report for Friday")
        task = {**state["tasks"][0], "id": "inbox-report", "title": "Draft the report outline",
                "duration_min": 20, "dependencies": []}
        body = {"revision": state["revision"], "item": task, "inbox_id": note_id}

        self.assertEqual(self.request("/api/tasks/save", body, token)[0], 400)
        _, unchanged = self.request("/api/state")
        self.assertEqual(unchanged["revision"], state["revision"])
        self.assertEqual(next(note["state"] for note in unchanged["inbox"] if note["id"] == note_id), "open")
        self.assertFalse(any(item["id"] == task["id"] for item in unchanged["tasks"]))

        task["duration_min"] = 45
        status, converted = self.request("/api/tasks/save", body, token)
        self.assertEqual(status, 200)
        self.assertEqual(converted["revision"], state["revision"] + 1)
        self.assertEqual(next(note["state"] for note in converted["inbox"] if note["id"] == note_id), "clarified")
        self.assertEqual(next(item["duration_min"] for item in converted["tasks"] if item["id"] == task["id"]), 45)

        body["revision"] = converted["revision"]
        body["item"] = {**task, "id": "duplicate-inbox-report"}
        self.assertEqual(self.request("/api/tasks/save", body, token)[0], 400)

    def test_task_graph_routes_sticky_notes_and_persists_attachments(self):
        _, state = self.request("/api/state")
        token = state["csrf_token"]

        def board(path, **data):
            nonlocal state
            status, result = self.request("/api/board/" + path, {"revision": state["revision"], **data}, token)
            self.assertEqual(status, 200, result)
            state = result

        board("capture", text="Task graph test project")
        project = state["inbox"][-1]["id"]
        board("route", id=project, facts={"actionable": True, "project": True})
        board("capture", text="Task graph test action", parent=project)
        action = state["inbox"][-1]["id"]
        board("move", id=action, x=131, y=246)
        self.assertEqual(state["board"]["cards"][action]["x"], 131)
        board("route", id=action, facts={"actionable": True, "action": "Draft a checklist", "minutes": 45})
        meta = state["board"]["cards"][action]
        task_id = meta["task_id"]
        self.assertEqual(meta["group"], "next")
        self.assertEqual(next(t["project_id"] for t in state["tasks"] if t["id"] == task_id), project)
        board("capture", text="Task graph test idea")
        idea = state["inbox"][-1]["id"]
        board("route", id=idea, facts={"actionable": False, "keep": "someday"})
        self.assertTrue(state["board"]["cards"][idea]["review_on"])
        self.assertEqual(len([t for t in state["tasks"] if t["id"] == task_id]), 1)
        board("capture", text="Task graph test scratch note")
        scratch = state["inbox"][-1]["id"]
        upload = Request(self.base + f"/api/attachment/upload?card={scratch}&name=demo.txt",
                         data=b"demo attachment", headers={"Content-Type": "text/plain", "X-Takt-Token": token})
        with urlopen(upload, timeout=10) as response:
            attached = json.load(response)
        file_id = next(file["id"] for file in attached["attachments"] if file["card_id"] == scratch)
        self.assertEqual(self.request("/api/attachment/" + file_id), (200, b"demo attachment"))
        result, state = self.request("/api/inbox/delete", {"revision": state["revision"], "id": scratch}, token)
        self.assertEqual(result, 200)
        self.assertEqual(self.request("/api/attachment/" + file_id)[0], 404)

    def test_revision_guard_validation_persistence_and_backup(self):
        _,state=self.request('/api/state');token=state['csrf_token']
        body={'revision':state['revision'],'item':{**state['tasks'][0],'duration_min':20}}
        self.assertEqual(self.request('/api/tasks/save',body,token)[0],400)
        body['item']['duration_min']=75
        status,updated=self.request('/api/tasks/save',body,token);self.assertEqual(status,200)
        self.assertEqual(self.request('/api/tasks/save',body,token)[0],409)
        self.assertEqual(Store(self.path).get()['revision'],updated['revision'])
        _,backup=self.request('/api/export.json');self.assertNotIn('plan',backup);self.assertEqual(backup['schema_version'],1)

    def test_plan_and_ical_export(self):
        _,state=self.request('/api/state')
        status,result=self.request('/api/plan',{'revision':state['revision']},state['csrf_token'])
        self.assertEqual(status,200);self.assertTrue(result['plan']['blocks'])
        status,ics=self.request('/api/export.ics');self.assertEqual(status,200)
        self.assertTrue(ics.startswith(b'BEGIN:VCALENDAR\r\n'))
        self.assertEqual(ics.count(b'BEGIN:VEVENT'),len(result['plan']['blocks']))
        self.assertTrue(all(len(line)<=75 for line in ics.split(b'\r\n')))
        self.assertIn(b'DTSTART:',ics)


if __name__=='__main__':unittest.main()
