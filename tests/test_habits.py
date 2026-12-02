import itertools
from datetime import datetime, timedelta
import tempfile
from pathlib import Path
import unittest

from planner.habits import expand_habits, planning_document, validate_habit
from planner.models import ValidationError, validate_document
from planner.search import solve
from planner.storage import Store
from test_planner import NOW, at, doc, task


class SpacingTests(unittest.TestCase):
    def test_duplicate_gym_tasks_use_different_days_even_with_old_same_day_plan(self):
        d = doc([task("a", title="Gym"), task("b", title=" gym ")], horizon_days=3)
        d["plan"] = {"blocks": [{"task_id": "a", "start": at(9), "end": at(10)}, {"task_id": "b", "start": at(10), "end": at(11)}]}
        result = solve(d, NOW)
        self.assertEqual(len(result["blocks"]), 2)
        self.assertEqual(len({b["start"][:10] for b in result["blocks"]}), 2)
        self.assertEqual(result["summary"]["retained"], 1)
        self.assertTrue(any("Activity spacing" in r for b in result["blocks"] for r in b["reasons"]))

    def test_explicit_group_shares_two_day_rule_across_different_names(self):
        d = doc([task("a", title="Legs", activity_group="Fitness", min_gap_days=2),
                 task("b", title="Upper body", activity_group="fitness")], horizon_days=5)
        result = solve(d, NOW)
        starts = [datetime.fromisoformat(b["start"]) for b in result["blocks"]]
        self.assertEqual(len(starts), 2)
        self.assertGreaterEqual(abs((starts[1].date() - starts[0].date()).days), 2)

    def test_explicit_zero_allows_same_day_sessions(self):
        result = solve(doc([task("a", title="Study", min_gap_days=0), task("b", title="Study")]), NOW)
        self.assertEqual(len(result["blocks"]), 2)
        self.assertTrue(result["mandatory_feasible"])

    def test_spacing_cannot_be_silently_broken_by_pins_or_deadlines(self):
        d = doc([task("a", title="Gym", pinned_start=at(9)), task("b", title="Gym", pinned_start=at(10))], horizon_days=3)
        result = solve(d, NOW)
        self.assertEqual(result["status"], "infeasible")
        self.assertEqual(len(result["blocks"]), 1)

    def test_fixed_event_counts_as_an_activity_session(self):
        d = doc([task("a", title="Gym")], [{"id": "fixed", "title": "GYM", "start": at(15), "end": at(16)}], horizon_days=3)
        result = solve(d, NOW)
        self.assertNotEqual(result["blocks"][0]["start"][:10], at(9)[:10])

    def test_small_spacing_models_match_independent_exhaustive_oracle(self):
        for required in itertools.product([True, False], repeat=3):
            tasks = [task(str(i), 60, i+1, required[i], title="Gym" if i<2 else "Report") for i in range(3)]
            result = solve(doc(tasks, horizon_days=2, work_end="10:00"), NOW)
            best = (-1,-1)
            for choice in itertools.product([-1,0,1], repeat=3):
                placed = [i for i in range(3) if choice[i]>=0]
                if len({choice[i] for i in placed}) != len(placed): continue
                if choice[0]>=0 and choice[1]>=0 and choice[0]==choice[1]: continue
                score=(sum(required[i] for i in placed), sum([1,3,6][i] for i in placed))
                best=max(best,score)
            self.assertEqual((result["summary"]["mandatory_scheduled"],result["summary"]["priority_points"]),best)


class HabitTests(unittest.TestCase):
    def habit_doc(self, habits, tasks=None, **settings):
        d = doc(tasks or [], horizon_days=7, **settings)
        d["habits"] = [validate_habit(h) for h in habits]
        return d

    def test_sleep_protects_previous_night_and_crosses_midnight(self):
        d = self.habit_doc([{"id":"sleep","title":"Sleep","kind":"fixed","time":"23:00","duration_min":480}])
        _, events = expand_habits(d)
        self.assertEqual(len(events), 8)
        self.assertEqual(events[0]["start"], "2026-12-06T23:00")
        self.assertEqual(events[0]["end"], "2026-12-07T07:00")

    def test_flexible_habit_uses_own_evening_and_weekend_window(self):
        d = self.habit_doc([{"id":"gym","title":"Gym","sessions_per_week":3,"weekdays":[0,2,5],"window_start":"18:00","window_end":"21:00","min_gap_days":2}])
        result = solve(planning_document(d), NOW)
        self.assertEqual(len(result["blocks"]), 3)
        days=[datetime.fromisoformat(b["start"]) for b in result["blocks"]]
        self.assertEqual({x.weekday() for x in days}, {0,2,5})
        self.assertTrue(all(18<=x.hour<21 for x in days))
        self.assertTrue(all("source_habit" in b for b in result["blocks"]))

    def test_classes_and_sleep_are_hard_constraints_for_habits(self):
        d = self.habit_doc([{"id":"study","title":"Study","sessions_per_week":1,"weekdays":[0],"window_start":"06:00","window_end":"10:00"},
                            {"id":"sleep","title":"Sleep","kind":"fixed","time":"23:00","duration_min":480}])
        d["events"]=[{"id":"class","title":"Classes","start":at(7),"end":at(9)}]
        result=solve(planning_document(d), NOW)
        self.assertEqual(result["blocks"][0]["start"],at(9))

    def test_occurrence_ids_are_stable_and_completion_is_not_regenerated(self):
        d=self.habit_doc([{"id":"gym","title":"Gym","sessions_per_week":2,"weekdays":[0,2],"window_start":"09:00","window_end":"12:00"}])
        tasks,_=expand_habits(d)
        first_id=tasks[0]["id"]
        d["habit_overrides"]={first_id:{"status":"done"}}
        again,_=expand_habits(d)
        self.assertEqual([t["id"] for t in tasks],[t["id"] for t in again])
        result=solve(planning_document(d),NOW)
        self.assertEqual(len(result["blocks"]),1)
        self.assertNotEqual(result["blocks"][0]["task_id"],first_id)

    def test_disabling_habit_removes_its_generated_commitments(self):
        d=self.habit_doc([{"id":"sleep","title":"Sleep","kind":"fixed","enabled":False}])
        self.assertEqual(expand_habits(d),([],[]))

    def test_conflicting_sleep_and_class_are_explained(self):
        d=self.habit_doc([{"id":"sleep","title":"Sleep","kind":"fixed","time":"23:00","duration_min":480}])
        d["events"]=[{"id":"class","title":"Early class","start":at(6),"end":at(8)}]
        result=solve(planning_document(d),NOW)
        self.assertTrue(result["fixed_conflicts"])
        self.assertTrue(any("Fixed commitments overlap" in w for w in result["warnings"]))

    def test_habit_validation_and_backup_preserve_fields(self):
        d=self.habit_doc([{"id":"gym","title":"Gym","sessions_per_week":3,"min_gap_days":2}])
        self.assertEqual(validate_document(d)["habits"][0]["min_gap_days"],2)
        for patch in ({"weekdays":[]},{"min_gap_days":-1},{"duration_min":20},{"window_end":"08:00","window_start":"09:00"}):
            with self.assertRaises(ValidationError):validate_habit({"id":"a","title":"Routine",**patch})

    def test_google_manual_changes_update_generated_occurrence_override(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/"db")
            state=store.get()
            state=store.change(state["revision"], lambda _: {**self.habit_doc([{"id":"gym","title":"Gym"}]), "demo_name":None})
            tasks,_=expand_habits(state)
            tid=tasks[0]["id"]
            updated=store.update_google(state["revision"],[],{tid:{"paused":True,"pinned_start":None}})
            self.assertTrue(updated["habit_overrides"][tid]["paused"])
            self.assertTrue(expand_habits(updated)[0][0]["paused"])


if __name__=="__main__":unittest.main()
