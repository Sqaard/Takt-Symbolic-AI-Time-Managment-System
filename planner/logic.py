"""A small, real forward-chaining engine over grounded Horn clauses.

Rules are grounded from the finite task graph. This is deliberately not a full
first-order theorem prover: conjunction, implication and fixed-point inference
are sufficient for dependency obligations and blocked-task propagation.
"""
from dataclasses import dataclass


@dataclass(frozen=True, order=True)
class Fact:
    predicate: str
    subject: str

    def __str__(self):
        return f"{self.predicate}({self.subject})"


@dataclass(frozen=True)
class Rule:
    name: str
    premises: tuple[Fact, ...]
    conclusion: Fact
    explanation: str


class KnowledgeBase:
    def __init__(self, facts=(), rules=()):
        self.facts = set(facts)
        self.rules = list(rules)
        self.derivations = []

    def infer(self):
        changed = True
        while changed:
            changed = False
            for rule in self.rules:
                if rule.conclusion not in self.facts and all(p in self.facts for p in rule.premises):
                    self.facts.add(rule.conclusion)
                    self.derivations.append({
                        "rule": rule.name, "premises": [str(p) for p in rule.premises],
                        "conclusion": str(rule.conclusion), "explanation": rule.explanation,
                    })
                    changed = True
        return self.facts


def cycle_members(tasks):
    """DFS with a recursion stack: only actual cycle members, not descendants."""
    pending = {t["id"]: t for t in tasks if t["status"] != "done"}
    color, stack, cycles = {}, [], set()

    def visit(node):
        color[node] = 1
        stack.append(node)
        for dep in pending[node]["dependencies"]:
            if dep not in pending:
                continue
            if color.get(dep, 0) == 0:
                visit(dep)
            elif color.get(dep) == 1:
                cycles.update(stack[stack.index(dep):])
        stack.pop()
        color[node] = 2

    for node in pending:
        if not color.get(node):
            visit(node)
    return cycles


def build_knowledge(tasks, no_window):
    facts, rules = [], []
    by_id = {t["id"]: t for t in tasks}
    cycles = cycle_members(tasks)
    for task in tasks:
        tid, title = task["id"], task["title"]
        facts.append(Fact("Task", tid))
        if task["status"] == "done":
            facts.append(Fact("Completed", tid))
            rules.append(Rule("R0", (Fact("Completed", tid),), Fact("Satisfied", tid),
                              f'“{title}” is complete; its dependency is satisfied.'))
            continue
        if task["mandatory"]:
            facts.append(Fact("Mandatory", tid))
        rules.append(Rule("R1", (Fact("Mandatory", tid),), Fact("Required", tid),
                          f'“{title}” is mandatory in this plan.'))
        if tid in no_window:
            facts.append(Fact("NoWindow", tid))
            rules.append(Rule("R3", (Fact("NoWindow", tid),), Fact("Blocked", tid),
                              f'«{title}»: {no_window[tid]}'))
        if tid in cycles:
            facts.append(Fact("CycleMember", tid))
            rules.append(Rule("R4", (Fact("CycleMember", tid),), Fact("Blocked", tid),
                              f'“{title}” belongs to a dependency cycle.'))
        for dep in task["dependencies"]:
            if by_id[dep]["status"] == "done":
                continue
            rules.append(Rule("R2", (Fact("Required", tid),), Fact("Required", dep),
                              f'Completing “{title}” requires “{by_id[dep]["title"]}”.'))
            rules.append(Rule("R5", (Fact("Blocked", dep),), Fact("Blocked", tid),
                              f'“{title}” is blocked by prerequisite “{by_id[dep]["title"]}”.'))
    kb = KnowledgeBase(facts, rules)
    kb.infer()
    return kb, cycles
