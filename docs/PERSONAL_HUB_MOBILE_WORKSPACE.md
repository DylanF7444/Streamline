# Companion desktop review and mobile capture

Companion **0.6.0 (versionCode 9)** adds a Desktop landing page. It retrieves
bounded display data from the Windows app, keeps encrypted offline downloads, and
collects new tasks, progress entries and reflections for delivery to the PC. Existing
step, Health Connect, travel, cloud-upload and phone screen-time controls are under
**Phone & connection**. No AI or provider account is required on the phone.

## Connect

1. Update both the Windows app and Android companion. Keep the PC awake and Hub open
   or in its tray, unlocked, with network refresh resumed and privacy masking off.
2. On the phone, open **Phone & connection**, then **Connect to Personal Hub / Settings**.
   Choose the step source whose Source ID you will register on Windows. Phone counting
   and Health Connect have independent identities and pairings.
3. On Windows, open **Logging → Metrics → Devices and transfer**. Register that source
   if needed, choose the PC's private Wi-Fi/Ethernet address, and start the LAN receiver.
   Create a pairing string and pair from the phone using the existing instructions in
   [Metrics](PERSONAL_HUB_METRICS.md). An existing saved LAN pairing also works.
4. After pairing, select the same registered source on Windows and choose
   **Desktop access for companion…**. Independently enable reading and/or new-entry
   capture, then Save. Existing metric/travel approval grants neither capability.
   Pairing again clears desktop-access approval; approve it again afterward.
5. Connect the phone to the same private network without cellular or VPN. Open
   **Desktop → Review desktop**, select a section and dates, and tap **Refresh from desktop**.

The desktop review/capture transport is pinned TLS on the existing opt-in LAN receiver.
It never exposes a public PC port or uses the cloud relay. Steps and separately approved
travel may continue using their previously configured cloud transport independently.
For remote desktop review, the supported workflow is to download views on the local
network first and use them offline afterward.

## Available data

| Section | Desktop data shown |
| --- | --- |
| Daily overview | Complete task-completion/progress counts and entered/timer minutes for the selected range, per-day counts, separate app/site totals, primary-source metric summaries |
| Weekly review | The Monday–Sunday week containing From, with the same complete Logging summaries |
| Tasks | Open, completed and archived local tasks, notes, priority, due date, list/tag labels and timer configuration |
| Calendar | Last loaded provider events and source state, local events and due-dated tasks overlapping the range |
| Alerts | Retained desktop Inbox items, state, severity, reason and safe summary |
| Watchlists | Watch name/type, enabled state, condition type, latest retained value and observation time |
| News | Retained news titles, summaries, publication time and desktop read state |
| Messages | Selected retained message headers/previews and read/category state, excluding Spam; no bodies or attachments |
| Source health | Opaque connection identity, current freshness state and last successful refresh |
| Activity | Task-completion facts and manual progress, notes and entered/timer duration labels |
| Reflections | Dated titles and private writing |
| Desktop screen time | Separate app and hostname duration totals, saved display names and automatic/overridden categories |
| Metrics | Primary-source summaries and individual measurements with source, time, unit and reporting day |
| Places | Saved names, categories, coordinates, notes, favorites and visit dates within the range |
| Travel history | Existing approved-device coordinate samples, timestamp, source and accuracy |

Dates use the desktop's configured timezone for range queries. The phone shows that
timezone and the time of each download. Date ranges are at most 31 days. Tasks, alerts,
news, watches, messages and source health show retained/current state rather than a
historical reconstruction. Weekly review uses its labeled Monday–Sunday period.

Swipe the section selector to reach additional sections. Search applies to the selected
section's displayed title/detail text. Each page contains up to 30 records; Next retrieves
the following page when needed and Previous uses cached pages when available. Download
each view/page that you need before leaving the local network. Empty, unavailable and
permission-denied results have explicit feedback. A failed refresh preserves the last
successful download for that query.

These are display projections from the PC's existing repositories and last-good provider
snapshots. Refreshing the phone never refreshes a provider. Refresh sources on Windows
to obtain new provider content. Calendar snapshots can be absent after a PC restart until
Windows loads them again. Phone review does not change read state, complete tasks, edit
existing writing, delete desktop records or start task timers. Those management actions
remain on Windows. The companion does not duplicate the desktop map renderer or charts;
it presents their underlying saved data and totals.

## Capture offline

Open **Desktop → Capture** and choose Progress, Reflection or Task. Enter a title,
optional notes/writing and date. Progress can include explicitly entered minutes; these
are never inferred from a task estimate. Its timestamp uses the selected phone-local day
and time of capture. A reflection uses the exact entered display date. A task uses that
date as its all-day due date in the desktop timezone.

**Save to phone queue** works offline, including before first pairing. Title/body,
capture type, date and minutes have encrypted draft autosave after a short typing pause.
**Send queued entries to desktop** sends durable entries and removes each phone queue
item only after the PC returns its exact saved acknowledgement. A transfer failure leaves
unconfirmed entries queued. Retrying, restarting or losing an acknowledgement cannot
duplicate an entry or restore one subsequently deleted on Windows. Identity conflicts are
rejected without overwriting desktop data.

Entries created while paired are bound to that PC certificate and step-source identity.
An entry made before pairing binds to the selected paired PC before its first send.
Changing step source or pairing to another PC cannot silently redirect a bound entry.
Select the original source/pairing to deliver it. Confirmed **Discard queued entry**
removes the phone copy; an already accepted desktop record remains there.

Desktop capture is manual. The existing 15/30/60-minute auto-sync service still transfers
only steps and separately enabled travel. Phone screen-time collection/history remains
phone-local and is not merged into Windows usage totals.

## Privacy, limits and removal

Reading is an explicit broad permission: it includes reflection text, message previews,
app/website identities and geographic coordinates. Approve only a phone you trust.
Capture approval is independent and only permits creation of the three record kinds.
There is no generic command, arbitrary query, provider mutation or credential export.
Full message bodies, attachments, vaults, private feed URLs, provider settings, Google
write bindings and raw operational errors are excluded.

- Network pause, Windows lock, privacy masking, receiver stop, source revocation/deletion
  and permission removal prevent new mobile operations. Requests recheck before returning
  content or committing a capture. In-flight transport has existing bounded timeouts.
- The phone's **Pause desktop transfers** blocks later requests before credentials,
  DNS or transport. It does not pause local collection or the separate step/travel sync.
- Downloads, drafts and queued writing are encrypted with Android Keystore in private
  storage and excluded from Android cloud backup/device transfer. The existing secure
  window flag protects app previews/screenshots. No content is logged or notified.
- At most 12 downloaded pages are retained; oldest pages are replaced. Downloads expire
  after seven days and are purged when the workspace is used, including periodic checks
  while open. **Clear downloaded desktop data** removes downloads immediately while
  retaining drafts and pending captures. Revocation cannot remotely erase an offline copy.
- Pending capture is capped at 500 entries and 4 MiB of serialized queue data; drafts and
  unsent entries remain until sent/discarded or Android app storage is cleared. Desktop
  records follow their ordinary local retention and backup rules.
- Read responses are capped below 256 KiB, with up to 50 rows accepted by the protocol.
  Long detail text continues in numbered cards/pages so writing remains readable in full.
  Queries review up to 10,000 display rows overall; alerts,
  watches, news and messages are capped at 1,000, local events at 5,000, and travel at 1,000
  samples per source/range. A limit notice directs full-history review to Windows.
- Content-free desktop capture receipts retain the record identity and payload hash,
  capped at 100,000. Receipts commit in the same SQLite transaction as their record and
  survive record deletion to prevent replay. They are device-local, excluded from shared
  sync/provider relay, and removed with the Hub data root. No schema migration is needed.

## Verification

Run `python -m pytest tests/test_mobile.py tests/test_metrics_receiver.py -q`, the Metrics
UI tests and complete Hub lane, Ruff, documentation consistency and import-boundary checks.
Run `scripts/build_android_steps.ps1` and `:app:assembleDebugAndroidTest`. JVM tests cover
query/capture bounds, response identity and pagination. Desktop tests cover populated
domain projections, TLS authentication, separate grants, privacy/lock/pause, transactional
rollback, deletion/restart replay protection, Unicode response bounds and old metrics API
compatibility. Device tests cover cache expiry/identity, exact acknowledgements, queue
preservation, pause-before-transport and the new navigation.

On an isolated emulator or test phone, run `:app:connectedDebugAndroidTest`, then verify
real PC pairing, read/capture grants, a downloaded view after disconnecting Wi-Fi, restart
with pending captures, delivery after PC resume, changed source/PC rejection, permission
revocation and clearing downloads. Automated fakes/builds do not establish physical-phone
or real-network acceptance. Publish only the APK through the configured stable private
[Drive delivery workflow](PERSONAL_HUB_ANDROID_DISTRIBUTION.md).
