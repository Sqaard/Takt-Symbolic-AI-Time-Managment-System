# Habits and a complete personal calendar

Version 1.2 combines source-calendar commitments, fixed routines, flexible
habits and one-off tasks. The interface remains in English.

## Calendar sources

Open Google Calendar in the sidebar and use Load calendars. Select the calendar
that contains your university timetable, and personal calendars that should
block task time. An empty primary calendar cannot supply an unselected timetable.

Enable Include source commitments and fixed routines in the Takt calendar
for a consolidated output. Takt copies source commitments and routines, then
adds flexible sessions and tasks. Originals are not modified; no guests
are invited. Source changes update their copies on the next sync. Edit a copied
class in its original calendar; edit a routine in Takt.

Week / 2 weeks / Month controls a 1–31-day horizon. A monthly range can cover
classes through December. The output contains the current planning horizon.
History is retained; future generated copies from an earlier horizon can be
removed when the horizon changes.

## Fixed routines

In Habits & routines, select Protect my sleep or New habit. Choose Fixed,
allowed weekdays, start time and duration. A 23:00 start with 480 minutes
protects 23:00–07:00. The previous evening is included where needed to protect
the first morning. Overnight blocks are split visually at midnight but remain
one continuous event in Google.

Fixed routines block task placement. If a routine and a source commitment
overlap, Takt reports the conflict rather than moving either automatically.

## Flexible habits

Choose a name, weekly target, duration, allowed weekdays, time window and
minimum day distance. Habits can use evenings/weekends independently of
general working hours. They still respect sleep, source events, lunch,
buffers and daily task workload limits.

Targets refer to calendar weeks, Monday–Sunday, prorated for partial weeks
at view edges. A rolling seven-day view crossing two weeks may therefore
show a different total than a single full calendar week. Stable occurrence
IDs store completion, pausing and manual Google moves per session.

## Repeated one-off tasks

Two tasks named Gym share an activity group and default to different calendar
days. Case and extra whitespace are ignored. In Session spacing, set a group
for different names such as Legs and Cardio, or choose a longer interval.
A distance of 2 leaves one full calendar day between session dates; it is
not an elapsed-time or medical recovery guarantee. Allow the same day overrides
the default. The strictest explicit group rule wins. Matching fixed events
also count as sessions.

Spacing is a hard constraint, including for pinned tasks. Incompatible
deadlines/pins produce an explanation rather than a silently broken interval.

## Demo mode

Demo planning works locally even when Google is connected. It is not a Google
error. Use this plan exits demo mode while retaining tasks; Start empty clears
the example after confirmation. A scenario is not published while in demo mode.
