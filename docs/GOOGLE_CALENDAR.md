# Live Google Calendar connection

Takt supports Google OAuth, live availability reads, a dedicated output
calendar, idempotent event updates and background synchronization. This is
independent of `.ics` import. The symbolic planning algorithm remains local.

## One-time setup

1. Run `setup.bat` on Windows, then start `run.bat`. Alternatively:

   ```console
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements-lock.txt
   .venv\Scripts\python app.py --open
   ```

2. In [Google Cloud Console](https://console.cloud.google.com/), create or
   choose a project and enable **Google Calendar API**.
3. Configure **Google Auth Platform** Branding/Audience. For a personal account,
   use External and add your Google email under Test users while in Testing.
4. Add these scopes under Data Access:

   ```text
   https://www.googleapis.com/auth/calendar.readonly
   https://www.googleapis.com/auth/calendar.app.created
   ```

5. Create an OAuth client of type **Web application**. Add this exact authorized
   redirect URI (adjust the port only if running Takt on another port):

   ```text
   http://127.0.0.1:8840/oauth/google/callback
   ```

6. Download the client JSON. In Takt, open **Google Calendar**, upload the JSON
   and select **Connect with Google**. Sign-in opens in the default browser.
7. After consent, return to Takt and select **Load calendars**. Choose source
   calendars, enable live reading/publishing, save settings and select **Sync now**.

An illustrated-style step list is also built into `/google-setup`. No Google
password is entered into Takt. Desktop clients and service accounts are not
accepted by this server-side Web OAuth flow.

## What synchronizes

- Selected source calendars contribute busy intervals. Recurring events are
  expanded by Google within the planning horizon; all-day events use their
  calendar time zone, with exclusive end dates. Cancelled, transparent,
  declined self-invitations and working-location events do not block time.
- Calendars exposing only free/busy access use the FreeBusy endpoint.
- Takt creates and maintains its own **Takt** calendar. It never writes to
  selected source calendars. Unmanaged events in the output calendar are
  preserved and treated as busy intervals.
- Replanning updates the same event IDs. Completing or removing a task removes
  its future block. Completed historical blocks are retained.
- A manual move/resize in the Takt Google calendar pins the new start and
  updates duration in Takt. Use 15-minute increments. An invalid manual time
  stops synchronization with an actionable message.
- Deleting a managed block pauses the task without completing it. Open the
  task in Takt and uncheck **Pause scheduling** to resume with a new block.
- Titles and task details are edited in Takt. Google timing changes are imported;
  manually renaming a managed Google block can be replaced by the Takt title.

Sync runs when you build a plan with live sync enabled, when you select Sync
now, and every 5 minutes if automatic sync is enabled. Takt must be running.
There is no public server, webhook or operation while the computer is off.
The UI refreshes connection/background state every 15 seconds when no form
is being edited.

## Consistency and failure behavior

Source availability must be read successfully before task events are published.
Incomplete/error responses are not treated as free time. Full paginated
snapshots are read within a maximum 31-day horizon; the output calendar is
read without a time filter so moved/deleted blocks can be reconciled.

Private ownership tags prevent editing unrelated events. Stable IDs are saved
before inserts so an interrupted response can be recovered without duplicates.
ETag conditions prevent overwriting manual edits made after the read phase.
Google writes are not one transaction: a network failure may leave only some
changes applied. The error is shown, and Sync now reconciles the next snapshot.
New external meetings arriving after the read phase are caught on the next sync.

The last successful sync and created/updated/removed counts are shown in the UI.
Demo scenarios remain local. Use this plan retains all tasks and exits demo mode before enabling live sync.

## Credentials and disconnect

Tokens/client secrets are stored under the current user profile, outside the
project directory. Windows uses user-bound DPAPI in LocalAppData; other systems
use a local file restricted to the current user. Secrets are excluded from HTTP
state, JSON backups, request logs and the submission ZIP. Authorization codes
are not logged. OAuth uses a single-use expiring state and PKCE.

Disconnect revokes Google access, removes saved account tokens and imported
availability, and leaves the existing Google calendar/events intact. The client
configuration remains available for reconnecting. You can also remove access
in Google Account settings.

External OAuth apps in **Testing** generally receive refresh tokens that expire
after 7 days for Calendar scopes. Reconnect when needed or use the appropriate
production configuration. Institutional Google accounts may require an admin.

## Verification

Tests use a stateful Google API double and do not access a personal account.
They cover creation, updates, no duplicates, deletion/resume, manual moves,
availability failures, interrupted inserts, ETag conflicts, recovery,
pagination, free/busy, all-day time zones, OAuth state/PKCE and Windows
credential encryption. A real-account smoke test requires your own OAuth
client and Google consent and is not claimed by these automated checks.

Official references:

- [OAuth Web server flow](https://developers.google.com/identity/protocols/oauth2/web-server)
- [Calendar authorization scopes](https://developers.google.com/workspace/calendar/api/auth)
- [Events listing](https://developers.google.com/workspace/calendar/api/v3/reference/events/list)
- [Conditional event updates](https://developers.google.com/workspace/calendar/api/v3/reference/events/update)

## Version 1.2 consolidated calendar

Source commitments and fixed routines can be mirrored into the Takt output calendar. Private source IDs keep copies distinct from flexible task blocks. Copies update on sync; their originals remain unchanged. Classes should be edited in their original calendar. See HABITS.md for routines, spacing and demo-mode behavior.
