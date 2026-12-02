# Version 1 verification

Verified on Windows on 1 December 2026.

## Automated checks

`python -m unittest discover -s tests -v`: **25 tests — OK**.

Coverage: forward chaining, fixed point, required/blocked propagation, cycles,
backtracking, mandatory goals, prerequisites, completed tasks, event buffers,
lunch, weekends, workload limits, deadlines, past-time exclusion, pinning,
stability and honest statuses under search limits.

One test compares **35 small randomized models** with independent exhaustive
enumeration of assignments and omissions. It checks mandatory-goal counts
and priority points.

HTTP tests cover static files, state, validation, write protection, revision
conflicts, SQLite persistence, backups, planning, 75-byte UTF-8 iCalendar
folding and prevention of port sharing. `node --check web/app.js` checks
JavaScript syntax.

## Browser checks

- Created a task with duration/deadline and checked its calendar block.
- Inspected explanations and pinned a time.
- Added an overlapping meeting: the unpinned task moved; the pinned one stayed.
- Changed the daily workload limit.
- Checked the search-versus-greedy example.
- Marked a task done and confirmed persistence after reload.
- Checked cycle explanations and the independent valid task.
- Opened rule, inference and search-trace panels.
- Restored the Study week demo; no JavaScript errors were observed.

## English edition

Labels, accessibility names, date/number formatting, duration units, solver
messages, validation errors, demo scenarios, export descriptions and
project documentation are translated to English. Scheduling remains in
Shanghai / UTC+8. Personal task names remain user content.

The original V1 browser checks covered .ics export; V1.1 adds live Google
integration. A real-account consent test still requires the user OAuth client.

## Version 1.1 Google integration

A stateful API double verifies live-sync behavior without a personal Google account.
See GOOGLE_CALENDAR.md for coverage and the required real-account activation step.

The full V1.1 suite passes **52 tests**, including a successful mocked OAuth
callback using the actual Google OAuth library and Windows DPAPI roundtrip.
In the browser, the isolated API double was synchronized twice: the first
run created one block and the second created/updated/removed zero blocks.
The real app connection screen was checked without uploading fake credentials.

## Version 1.2

72 automated tests pass, including repeated-activity spacing, explicit overrides, pinned conflicts, fixed-event anchors, overnight sleep, habit time windows, occurrence completion/persistence, habit CRUD/backup, demo promotion, consolidated source copies, Inbox capture, daily highlights, reviews and task clarification. Source edits/cancellations update only copies. The browser was used to create sleep and gym routines in an isolated account double, generate a weekly plan, and inspect the redesigned interface.

A real-account smoke test on 1 December read four user-selected calendars
for December 1–31 and imported 68 commitments including boundary context.
All eight existing tasks were placed; the two Gym tasks use different dates.
A repeated live sync created/updated/removed zero events and retained 75
managed blocks. Eleven overlaps among fixed input commitments were reported
without silently changing those commitments.
