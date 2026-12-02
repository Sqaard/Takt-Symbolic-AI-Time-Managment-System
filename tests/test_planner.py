import itertools
import random
import unittest
from datetime import datetime, timedelta

from planner.logic import Fact, KnowledgeBase, Rule, build_knowledge
from planner.models import ValidationError, validate_document
from planner.search import solve

DAY = "2026-12-07"
NOW = datetime(2026, 12, 6, 18)


def at(hour, minute=0, offset=0):
    return (datetime.fromisoformat(DAY) + timedelta(days=offset, hours=hour, minutes=minute)).isoformat(timespec="minutes")


def task(tid, duration=60, priority=2, mandatory=True, deps=(), earliest=None, deadline=None, **extra):
    return {"id": tid, "title": tid, "duration_min": duration, "priority": priority,
            "mandatory": mandatory, "dependencies": list(deps), "status": "todo", "preference": "any",
            "earliest": earliest, "deadline": deadline, "pinned_start": None, **extra}


def doc(tasks, events=(), **settings):
    return validate_document({"schema_version": 1, "tasks": tasks, "events": list(events), "settings": {
        "start_date": DAY, "horizon_days": 1, "work_start": "09:00", "work_end": "12:00",
        "weekdays": [0, 1, 2, 3, 4], "lunch_enabled": False, "break_min": 0,
        "daily_limit_min": 180, **settings}})


class KnowledgeTests(unittest.TestCase):
    def test_forward_chaining_reaches_fixed_point(self):
        a, b, c = Fact("A", "x"), Fact("B", "x"), Fact("C", "x")
        kb = KnowledgeBase([a], [Rule("second", (b,), c, ""), Rule("first", (a,), b, "")])
        self.assertIn(c, kb.infer())
        self.assertEqual(len(kb.derivations), 2)
        kb.infer()
        self.assertEqual(len(kb.derivations), 2)

    def test_mandatory_and_blocked_propagate_in_opposite_directions(self):
        tasks = doc([task("a", mandatory=False), task("b", mandatory=False, deps=["a"]), task("c", deps=["b"])])["tasks"]
        kb, _ = build_knowledge(tasks, {"a": "no room"})
        for tid in ("a", "b", "c"):
            self.assertIn(Fact("Required", tid), kb.facts)
            self.assertIn(Fact("Blocked", tid), kb.facts)

    def test_cycle_and_descendant_are_distinguished(self):
        result = solve(doc([task("a", deps=["b"]), task("b", deps=["a"]), task("c", deps=["b"])]), NOW)
        self.assertEqual(result["status"], "infeasible")
        codes = {x["task_id"]: x["code"] for x in result["unscheduled"]}
        self.assertEqual(codes, {"a": "cycle", "b": "cycle", "c": "blocked_dependency"})


class SearchTests(unittest.TestCase):
    def test_backtracking_beats_priority_greedy(self):
        result = solve(doc([task("flex", 120, 3, deadline=at(12)), task("tight", 60, 1, deadline=at(10))]), NOW)
        self.assertEqual(result["baseline"]["mandatory_scheduled"], 1)
        self.assertEqual(result["summary"]["mandatory_scheduled"], 2)
        self.assertEqual(result["status"], "optimal")
        self.assertEqual({b["task_id"]: b["start"] for b in result["blocks"]}, {"tight": at(9), "flex": at(10)})

    def test_required_beats_high_priority_optional(self):
        result = solve(doc([task("wish", priority=3, mandatory=False, deadline=at(10)), task("must", priority=1, deadline=at(10))]), NOW)
        self.assertEqual([b["task_id"] for b in result["blocks"]], ["must"])
        self.assertEqual(result["status"], "optimal")

    def test_optional_prerequisite_is_inferred_required_and_placed_before_goal(self):
        result = solve(doc([task("parent", mandatory=False), task("child", deps=["parent"])]), NOW)
        self.assertEqual(result["summary"]["scheduled"], 2)
        self.assertIn("Required(parent)", result["knowledge"]["facts"])
        blocks = {b["task_id"]: b for b in result["blocks"]}
        self.assertLessEqual(blocks["parent"]["end"], blocks["child"]["start"])
        self.assertNotIn("Completed(parent)", result["knowledge"]["facts"])

    def test_done_prerequisite_is_not_scheduled_again(self):
        result = solve(doc([task("done", status="done"), task("next", deps=["done"])]), NOW)
        self.assertEqual([b["task_id"] for b in result["blocks"]], ["next"])
        self.assertIn("Satisfied(done)", result["knowledge"]["facts"])

    def test_buffer_for_fractional_fixed_event(self):
        result = solve(doc([task("a", 30)], [{"id":"e","title":"meeting","start":at(9,7),"end":at(9,37)}], break_min=15), NOW)
        self.assertEqual(result["blocks"][0]["start"], at(10))

    def test_buffers_and_daily_capacity(self):
        result = solve(doc([task("a"), task("b"), task("c")], break_min=15, daily_limit_min=120), NOW)
        self.assertEqual(len(result["blocks"]), 2)
        a, b = result["blocks"]
        self.assertGreaterEqual(datetime.fromisoformat(b["start"])-datetime.fromisoformat(a["end"]), timedelta(minutes=15))
        self.assertEqual(result["status"], "infeasible")

    def test_no_lunch_or_weekend_tasks(self):
        result = solve(doc([task("a", 120)], work_start="12:00", work_end="16:00", lunch_enabled=True,
                           lunch_start="13:00", lunch_end="14:00"), NOW)
        self.assertEqual(result["blocks"][0]["start"], at(14))
        d = doc([task("a")]); d["settings"]["start_date"] = "2026-12-06"
        self.assertFalse(solve(d, datetime(2026,12,5))["blocks"])

    def test_not_scheduled_in_past_and_deadline_is_end_bound(self):
        result=solve(doc([task("past",deadline=at(10)),task("future",30,deadline=at(11))]), datetime(2026,12,7,10,7))
        self.assertEqual([b["task_id"] for b in result["blocks"]], ["future"])
        self.assertEqual(result["blocks"][0]["start"], at(10,15))
        self.assertLessEqual(result["blocks"][0]["end"], at(11))

    def test_pin_is_fixed_and_implies_obligation(self):
        result=solve(doc([task("pin",mandatory=False,pinned_start=at(11)),task("a",30)]),NOW)
        self.assertEqual(next(b for b in result["blocks"] if b["task_id"]=="pin")["start"],at(11))
        self.assertEqual(result["summary"]["mandatory_total"],2)

    def test_conflicting_pins_never_overlap(self):
        result=solve(doc([task("a",pinned_start=at(9)),task("b",pinned_start=at(9))]),NOW)
        self.assertEqual(result["status"],"infeasible")
        self.assertEqual(len(result["blocks"]),1)

    def test_stability_precedes_earlier_start(self):
        d=doc([task("a")]); d["plan"]={"blocks":[{"task_id":"a","start":at(11),"end":at(12)}]}
        result=solve(d,NOW)
        self.assertEqual(result["blocks"][0]["start"],at(11))
        self.assertEqual(result["summary"]["retained"],1)

    def test_limit_is_unknown_not_proven_infeasibility(self):
        result=solve(doc([task("flex",120,3,deadline=at(12)),task("tight",60,1,deadline=at(10))]),NOW,time_limit=0)
        self.assertEqual(result["status"],"unknown")
        self.assertFalse(result["optimality_proven"])
        self.assertFalse(result["mandatory_feasible"])

    def test_overnight_event_blocks_both_days(self):
        result=solve(doc([task("a")],[{"id":"night","title":"trip","start":at(8),"end":at(10,offset=1)}],horizon_days=2),NOW)
        self.assertEqual(result["blocks"][0]["start"],at(10,offset=1))

    def test_against_independent_exhaustive_oracle(self):
        rng=random.Random(19)
        for _ in range(35):
            tasks=[]
            for i in range(3):
                start=rng.randrange(3); end=rng.randrange(start+1,5)
                tasks.append(task(str(i),rng.choice([15,30]),rng.randint(1,3),rng.choice([True,False]),
                                  deps=[str(i-1)] if i and rng.random()<.3 else [],earliest=at(9,start*15),deadline=at(9+end//4,(end%4)*15)))
            d=doc(tasks,work_end="10:00",daily_limit_min=60)
            best=(-1,-1)
            for choices in itertools.product(range(-1,4),repeat=3):
                intervals={};valid=True
                for t,start in zip(tasks,choices):
                    if start<0:continue
                    a=datetime.fromisoformat(at(9))+timedelta(minutes=15*start);b=a+timedelta(minutes=t["duration_min"])
                    if a<datetime.fromisoformat(t["earliest"]) or b>datetime.fromisoformat(t["deadline"]) or b>datetime.fromisoformat(at(10)):
                        valid=False;break
                    intervals[t["id"]]=(a,b)
                if not valid:continue
                for t in tasks:
                    if t["id"] not in intervals:continue
                    a,b=intervals[t["id"]]
                    if any(dep not in intervals or intervals[dep][1]>a for dep in t["dependencies"]):valid=False;break
                if any(a[0]<b[1] and b[0]<a[1] for a,b in itertools.combinations(intervals.values(),2)):valid=False
                if not valid:continue
                score=(sum(t["mandatory"] for t in tasks if t["id"] in intervals),sum({1:1,2:3,3:6}[t["priority"]] for t in tasks if t["id"] in intervals))
                best=max(best,score)
            result=solve(d,NOW,time_limit=2)
            self.assertFalse(result["stats"]["limit_reached"])
            self.assertEqual((result["summary"]["mandatory_scheduled"],result["summary"]["priority_points"]),best,tasks)


class ValidationTests(unittest.TestCase):
    def test_missing_dependency_is_rejected(self):
        with self.assertRaises(ValidationError):doc([task("a",deps=["missing"])])

    def test_boolean_duration_and_non_grid_duration_rejected(self):
        for value in (True,20,-15,0):
            with self.assertRaises(ValidationError):doc([task("a",duration=value)])

    def test_invalid_clock_and_weekdays_rejected(self):
        for settings in ({"work_start":"09:07"},{"weekdays":[]},{"work_end":"08:00"},{"lunch_enabled":True,"lunch_start":"08:00"}):
            with self.assertRaises(ValidationError):doc([],**settings)


if __name__=="__main__":unittest.main()
