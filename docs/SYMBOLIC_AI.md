# Symbolic model and search algorithm

## Problem and representation

Assign tasks to times in a finite horizon under deadlines, dependencies,
fixed events and workload limits. Select useful optional tasks and preserve
previous blocks when possible.

A task is a symbol with explicit `duration`, `priority`, `mandatory`,
`earliest`, `deadline`, `dependencies`, `status`, `preference` and
`pinned_start` attributes. Dependencies form a directed graph.
`Depends(B, A)` means A must finish before B starts. Completed tasks satisfy
prerequisites without reserving another block. Events and calendar rules
are stored separately. Time uses a 15-minute grid and half-open intervals.

## Production rules

`KnowledgeBase` executes grounded Horn clauses: positive premises imply
one conclusion. It has no general formula parser, resolution or full
first-order unification.

```text
R0: Completed(t) -> Satisfied(t)
R1: Mandatory(t) -> Required(t)
R2: Required(t) AND Depends(t, p) -> Required(p)
R3: NoWindow(t) -> Blocked(t)
R4: CycleMember(t) -> Blocked(t)
R5: Blocked(p) AND Depends(t, p) -> Blocked(t)
```

The dependency graph grounds R2/R5. For `Depends(slides, report)`, the engine
generates `Required(slides) -> Required(report)`, without runtime unification.
Whenever all premises hold and the conclusion is new, it is added. Finite,
positive rules terminate at a fixed point. Each derivation records the rule,
premises and conclusion.

`NoWindow` is computed against individual duration, fixed availability,
working hours, current time, deadline and pinning. Interactions with other
flexible tasks are handled by search. Cycles are detected by DFS with a
recursion stack: only actual members receive `CycleMember`, then R5 blocks
descendants. Completed tasks are excluded from the unfinished graph.

## State space

```text
(index, assignments, occupied_with_buffers, daily_loads)
```

Tasks follow a topological variable-assignment order, not a chronological
execution order. Independent tasks assigned later may receive earlier times.
Actions place the current task in a domain window or leave it unscheduled.
A placement is rejected for a missing/late prerequisite, overlap, insufficient
buffer or exceeded daily load.

Skipping a mandatory task allows a valid partial schedule under overload;
that result is never presented as a complete feasible plan.

## Lexicographic objective

```text
maximize (
  scheduled mandatory goals,
  total priority points,
  exactly retained previous blocks,
  -slots outside preferred times,
  -sum of start indices
)
```

Priority weights: low = 1, medium = 3, high = 6. Mandatory goals are unfinished
mandatory or pinned tasks. Required prerequisites get preference in search
ordering; placing a goal still requires its prerequisites. Pinning restricts
the domain to one start time; conflicting pins do not move automatically.

## Search and bounds

DFS uses backtracking. A greedy priority-first baseline supplies the initial
incumbent. The best observed objective vector is retained.

The optimistic bound assumes all remaining tasks fit, retain their maximum
possible old blocks, achieve minimum individual preference penalties and
start individually as early as possible. Future conflicts are relaxed, so
this bound cannot underestimate the best reachable continuation. A branch
whose bound cannot beat the incumbent may be safely pruned.

Time/node limits make this an anytime search. Returned partial assignments
respect constraints and dependencies of included tasks. `feasible` and
`unknown` do not claim proven optimality.

## Backtracking example

Hours 09:00–12:00, no buffer. Both tasks mandatory:

- A: 120 minutes, high priority, deadline 12:00.
- B: 60 minutes, low priority, deadline 10:00.

Greedy places A at 09:00–11:00 and loses B. Search tries a later A and
finds B at 09:00–10:00, A at 10:00–12:00.

## Scope of claims

An independent exhaustive oracle checks small randomized models against the
two main objective components. Other tests cover stability, fixed events,
deadlines and statuses. Optimality refers to the model, grid and horizon;
it does not guarantee human productivity or uniqueness. Block reasons list
verified conditions. Minimal unsatisfiable cores and per-time counterfactual
explanations are future extensions.

## Habits and activity constraints in V1.2

Fixed habits expand into protected time intervals, including intervals across midnight. Flexible habits expand into weekly session goals with stable IDs and individual day/time domains. The same symbolic solver assigns those sessions. Repeated activity groups add the hard constraint abs(day(A)-day(B)) >= gap, also checked against matching fixed commitments. An explicit zero allows same-day sessions; otherwise the group defaults to different days. The strictest explicit group interval is used. These checks run in both the greedy baseline and branch-and-bound search, so no returned plan silently breaks them. Group rules are displayed with block explanations.
