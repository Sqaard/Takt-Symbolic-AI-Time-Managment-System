# Takt: productivity design grounded in Jedi Techniques

Research date: 1 December 2026. This is a proposal, not an implementation release.
The application and the user's calendars were not changed during this research.

## Research scope and attribution

The primary book is Maxim Dorofeev's *Jedi Techniques* (*Dzhedayskiye tekhniki*).
I read its publicly available publisher excerpts, including the practical chapter,
and checked its contents and publisher/author materials. Supplementary techniques
were checked against public materials from the authors of GTD, Deep Work,
Atomic Habits and Make Time. This is not a claim to have read complete licensed
editions of all five books during this session.

Book-derived principles are identified below. UI designs, defaults, data fields,
formal rules, priorities and acceptance criteria are proposed engineering choices.
They are not quotations from, or quantitative prescriptions of, those books.

## Source ledger

| ID | Primary/official source | Use |
|---|---|---|
| J1 | [Publisher book page](https://www.mann-ivanov-ferber.ru/catalog/product/dzhedajskie-texniki/) | Purpose, recovery and economy of mental effort. |
| J2 | [Official contents and introductory excerpt](https://www.mann-ivanov-ferber.ru/assets/files/bookparts-new/dzhedajskie-texniki/new_Jedi_read_stamped.pdf) | Chapter 3 topics: recovery, unloading memory, inbox processing, task formulation, external storage, reviews and reduced switching. Chapter locations are identified, not treated as proof of unread chapter details. |
| J3 | [Official practical chapter](https://www.mann-ivanov-ferber.ru/assets/files/bookparts-new/dzhedajskie-texniki/Jedi_blog_stamped.pdf) | Sections 5.1–5.8 and 5.10: batching, interests/ideas, reviewable incubation, checklists, agendas, bounded small-task sessions and a small next-action frontier for projects. |
| J4 | [Publisher extract on clear tasks and distraction](https://blog.mann-ivanov-ferber.ru/2017/05/04/kogda-prixodit-panicheskij-monstr-i-zachem-vospityvat-svoyu-obezyanku/) | A clear unified execution list, task preparation and notification restraint. |
| J5 | [Publisher discussion of mental effort](https://biz.mann-ivanov-ferber.ru/2018/08/27/kak-vospitat-svoyu-obezyanu-sberech-mysletoplivo-i-navesti-poryadok-v-delax/) | Explains the attention/decision-cost framing. It is not a validated personal energy measurement. |
| G1 | [David Allen: What is GTD?](https://gettingthingsdone.com/what-is-gtd/) | Capture, clarify, organize, reflect and engage. |
| D1 | [Cal Newport: Take Control of Your Time](https://calnewport.com/focus-week-take-control-of-your-time/) | Deliberate time blocks and revising the remaining day after disruption. |
| A1 | [James Clear: Habit stacking](https://jamesclear.com/habit-stacking) | Attach a new habit to an existing behavior; the author credits BJ Fogg for this method. |
| A2 | [James Clear: Two-Minute Rule](https://jamesclear.com/how-to-stop-procrastinating) | A small starting version of a habit; this is different from processing quick inbox actions immediately. |
| M1 | [Make Time: the authors' framework](https://maketime.blog/) | Daily Highlight, distraction control, energy and reflection. |

## Product direction

Takt already has explicit constraints, calendar integration, habits, protected
sleep intervals and activity spacing. Its next major improvement should prepare
work for execution and reduce repeated decisions. A physically available hour
does not by itself mean that another demanding task is appropriate.

The default day view should answer: What is my next concrete action? Why now?
What do I need to start? What can wait? A month calendar remains available for
orientation, but should not be the only way to work with the system.

## Priority 0: trustworthy inputs

These are Takt-specific requirements, motivated by the external-storage principle.

- Distinguish imported commitments, fixed routines and movable task proposals.
- Show source and display time zone, sync freshness and unresolved conflicts.
- Keep demo examples distinct from personal commitments.
- Review overlapping source events instead of reporting the entire calendar
  conflict-free merely because all task blocks fit around them.
- Keep a visible sync error if source availability cannot be read.

Acceptance: two overlapping imported classes remain a reviewable input conflict;
they are not silently moved or presented as a solved personal timetable.

## Priority 1: capture, clarify and review

### Inbox with almost no friction

Grounding: J2/J4; G1 supports the capture/clarify distinction.

Add an Inbox entry point requiring only text. Duration, priority, deadline and
dependencies are optional until clarification. A captured thought is not yet a
promise and must not automatically become a Google event.

The review flow classifies a record as an action, project, dated commitment,
reference, deferred idea or discarded item. These are storage/lifecycle types;
the execution screen still presents one coherent set of eligible next actions.

Acceptance: capturing “AI report” preserves it immediately, creates no calendar
block and does not require answering a form before returning to current work.

### Ready-to-start actions

Grounding: J4; project handling is also illustrated in J3 section 5.10.1.

Separate a desired outcome from the next action. Suggest a concrete operation,
object and visible stopping condition. Example:

- Project: submit the Symbolic AI report.
- Next action: open the draft and write three observations about the planner results.
- Finish condition: three observations saved in the draft.

If investigation is the real work, allow a bounded investigative action such as
listing three candidate explanations in a note. Do not ban all thinking verbs
or pretend a simple verb checker understands semantics. Clarification prompts
should be advisory and easy to override.

Expose one or a few next actions per project. Keep the complete dependency graph
available internally for planning and the course demo; avoid forcing users to
inspect that graph before every action.

Acceptance: a project is retained even when its next action is not yet known.
A completed predecessor releases a blocked action. A merely planned predecessor
does not make that action executable now.

### Real deadlines and tentative placement

Grounding: the external-storage/calendar distinction in J2; design is ours.

Keep fixed events, actual deadlines and tentative work blocks distinct. A preferred
work date is not a newly invented hard deadline. Add lifecycle states ready,
waiting, deferred and needs-clarification separately from schedule placement.

Acceptance: an uncompleted proposed 10:00 block triggers a sensible reschedule
or review; it does not make the task falsely overdue if its actual deadline is later.

### Daily and weekly reviews

Grounding: J2 section 3.6; reviewable idea lists are explicit in J3 section 5.3.

Provide a short guided daily review: clarify inbox items, inspect today's
commitments, choose what matters, check capacity and accept the draft plan.
The weekly review checks active projects, missing next actions, waiting items,
upcoming deadlines, habits, calendar conflicts and deferred ideas.

Proposed editable defaults: a few minutes daily and a longer weekly session.
They are product starting points, not exact requirements attributed to the book.
Reserve review time using the existing habit engine; completing a review should
record reviewed decisions, not just ticking a calendar block.

Acceptance: every active project is either associated with a next action, waiting
for a named input, or consciously deferred. A review reveals forgotten items.

## Priority 2: a manageable execution day

### Effort-aware scheduling and recovery

Grounding: J1/J5; the model is an application-specific approximation.

Offer optional low/medium/high mental-effort labels, preferred focus windows and
a user-set daily limit for demanding sessions. Account for demanding classes
if the user labels them as such. Keep physical effort separate: Gym is not just
another abstract unit of mental work.

Protect sleep, lunch, transitions and recovery. Preserve some available capacity
for uncertainty instead of filling every gap automatically. A configurable
reserve percentage can be tested; no universal percentage is asserted here.

Do not display a supposedly measured remaining “thought fuel” percentage, infer
medical states from a calendar, or claim that a break restores a fixed quantity.
These are user preferences and subjective feedback, not physiology simulation.

Acceptance: on a user-declared low-capacity day, optional demanding tasks yield
before protected recovery. Mandatory conflicts are explained rather than concealed.

### Focus and bounded small-task batches

Grounding: J3 sections 5.1/5.8 and J4; D1 reinforces deliberate focus blocks.

Add an execution card containing the current action, outcome and required links.
Allow focus sessions, with quick capture of an interruption without leaving the
session. The app may hide its own distractions; do not promise OS-level blocking
of all other notifications without implementing that capability.

Group suitable small administrative tasks into a bounded container with a
checklist. Members keep their identities and completion states. Use domain/context
compatibility and deadlines; never delay an urgent action merely to fill a batch.
The outer block follows Takt's 15-minute grid; the inner timer may be independent.

Acceptance: three small messages can share one administrative block without
becoming three separate Google interruptions. Finishing the block does not
automatically mark every member complete.

### A daily highlight

Supplement: M1, compatible with the prepared-action approach.

Let the user choose one meaningful result for the day and reserve suitable time.
The planner can propose a candidate with an explanation but should not decide
personal meaning solely from urgency or numerical priority.

Acceptance: marking a highlight changes scheduling preference while leaving
mandatory commitments and genuine hard deadlines respected.

## Priority 3: reusable routines and information at the right moment

### Checklists, preparation and agendas

Grounding: J3 sections 5.6/5.7.

Attach checklists to recurring situations: preparing for the gym, starting a
study session or preparing for a teacher consultation. Link references directly
to the action that uses them. Store questions for a person/topic and surface
the list with the matching meeting.

Distinguish a checklist item from time-consuming preparation or travel. Packing
a bottle need not create a separate calendar event; a 30-minute journey must
consume real time. Ask for locations/travel times before assuming them.

Acceptance: a gym block includes required travel/change time when configured;
a consultation offers its accumulated questions without automatically messaging anyone.

### Deferred interests and an idea incubator

Grounding: J3 sections 5.2–5.4.

Add reference/deferred records with why the idea matters and a review date.
They are excluded from the task solver until explicitly activated. Put a bounded
review session on the calendar, not every stored book/article/idea.

Acceptance: saving an interesting book creates no task deadline, overdue badge
or recurring pressure. Reviewing it can activate a next action or archive it.

### Anchored habits and small starts

Supplement: A1/A2. These are not presented as Dorofeev's named techniques.

Extend habits with optional anchors such as after lunch or after the final class,
an allowed delay and a small starting ritual. Use the matching event on each date
and explain what happens if no anchor exists.

Keep started/minimum-practice/full-session outcomes distinct. Preparing a gym
bag does not count as a complete gym visit. A two-minute starter can live inside
a 15-minute reserved block; shrinking the calendar grid is not required.

Acceptance: after a class moves, its anchored habit can move with it while keeping
sleep, spacing and travel constraints. Missing an anchor produces a fallback or review.

### Rescheduling with feedback

Engineering proposal consistent with review and clearer actions.

Ask what remains after partial work. On repeated postponement, offer to clarify,
split, defer or drop a task. Any postponement threshold is configurable. Do not
automatically increase urgency forever or infer a personal failing.

Acceptance: an unfinished 90-minute action with 30 minutes of remaining work
reschedules the remaining work and records the completed effort honestly.

## Proposed symbolic representation

Keep lifecycle and placement separate:

```text
InboxItem -> clarified decision -> Action / Project / Event / Reference / Idea
Action.lifecycle = ready | waiting | deferred | needs_clarification | done
Action.placement = unscheduled | proposed | accepted | pinned
```

Possible fields: next_action, finish_condition, project_id, available_after,
actual_deadline, context, mental_effort, daily_highlight, reference_links,
checklist_id, remaining_minutes, habit_anchor and habit_outcome.

Illustrative rules, not a claim that arbitrary text can be parsed into logic:

```text
Clarified(t) AND NextActionConfirmed(t) AND PreconditionsSatisfied(t)
    -> ReadyNow(t)
WaitingFor(t, x) AND NOT Received(x) -> ExcludeFromReadyList(t)
Deferred(t) -> ExcludeFromScheduling(t)
Protected(r, interval) -> CannotOverlapNewWork(interval)
RepeatedPostponement(t) -> SuggestReview(t)
```

The current engine supports positive grounded Horn rules. Negated conditions
would need explicit complementary facts such as NotReceived(x), or preprocessing.
Do not paste the illustrative negation directly into the existing inference engine.

Separate hard constraints (calendar commitments, real deadlines, dependencies,
habit intervals and selected limits) from soft objectives (retention, preferred
focus windows, batching, reserve and important-project progress). Preserve honest
feasible/optimal/unknown statuses and explain any unscheduled required work.

## Rollout and evaluation

1. First deliver Inbox, clarification, project/next-action separation and a review
   flow. Reuse the current calendar/habit infrastructure.
2. Add effort preferences, protected reserve, a simple execution card and bounded
   administrative batches. Keep defaults editable and avoid dashboard complexity.
3. Add anchored habits, reusable checklists, consultation agendas and postponement
   feedback after real use identifies useful patterns.

Track time spent managing the planner, time to start a prepared action, important
project progress, repeated postponements, hard-constraint violations and a brief
subjective sense-of-control rating. Filled calendar hours and checkbox counts
alone should not be the success metric.

Run small personal experiments with a baseline and one change at a time.
Self-help techniques are design hypotheses; attribution is not evidence that
every proposed feature will help this particular user.
