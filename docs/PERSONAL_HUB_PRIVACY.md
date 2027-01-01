# Personal Hub privacy and data boundary

## Bounded legacy phone uploads — December 31, 2026

Companion **0.13.1 (35)** stages legacy folder transfers in the app's private cache to
avoid loading entire travel archives into memory. Plaintext staging is used locally in
both protection modes. Protected shared-folder files retain the established protection
format; decrypted staging is not inspected for profile metadata until authentication
of the complete encrypted file succeeds. Staging is removed after ordinary success or
failure. Process termination can retain private staging until a later legacy upload
cleans files older than 24 hours or Android clears the cache. No coordinates, passphrases
or provider exception content are added to status messages or filenames.

Temporary and published file bytes are checked before a successful upload is reported.
Sharing choices, recorder retention, source identity, folder access and transfer limits
are unchanged. This update does not activate incremental sync or delete phone history.

## Incremental sync candidate — December 31, 2026

V2 shares only existing approved portable collections in a separate private folder
namespace. Credentials, timers, provider write bindings, source permissions, precise
content in filenames/logs and Local Assistant data remain excluded. Receiving phone
history never starts collection or grants source access. Pause/privacy/lock and context
checks precede vault, document I/O, native commit and publication. They cannot cancel
every OS operation already issued. FolderSync/cloud clients operate independently.
Companion **0.15.0 (39)** can instead write one upload file per day and read nothing from the
shared folder. The file holds the same selected categories with the same protection: readable by
anyone with folder access unless a passphrase is set. Its name shows the day and a random writer
ID. Copies of its sections stay in app-private storage for 30 days. Turning a category off does
not remove records already in a file.

Logical deletion retains suppression identities and original versions in private
journals and encrypted recovery archives for explicit recovery/restoration. Native
recorder clear and sync disconnect do not erase delivered copies or the provider's
version history. No destructive archive or tombstone garbage collection is enabled.
Storage warnings/limits hold replication without trimming native retention. Rejoin
keeps the full original database/queues privately and requires explicit choice of the
checkpoint; old drafts are not automatically republished. See
[Device sync](PERSONAL_HUB_DEVICE_SYNC.md) for controls and limitations. APK publication
uses its existing separate private Drive file and never includes histories or databases.

## Adaptive travel and local capacity — December 30, 2026

Companion **0.12.0 (33)** uses optional Android significant-motion events in memory during
explicit travel recording to restore detailed requests after a stationary interval. Events
are not stored or shared and no additional permission, SDK, account or location provider
is introduced. Turning adaptive sampling off retains fixed five/ten-second requests.
Collection/sharing consent, provider/accuracy labels, notification privacy, deletion and
manual restart requirements remain. See [adaptive travel](PERSONAL_HUB_LOCATION_HISTORY.md).

The phone retains up to 90 days or 2,000,000 observations, replacing the former 100,000-point
ceiling. Old observations expire even if untransferred; in-retention queued points are not
automatically discarded at capacity. Low-space/full failures stop recording explicitly.
The schema 2 index migration preserves history and acknowledgments. Local operational
health shows sample capacity, database/free-disk size, last saved fix time/provider/accuracy,
dropped queue counts and the last successful travel folder publication. Publication is not
PC receipt. The publication marker clears on phone-history deletion/folder disconnect.
Shared-folder limits are unchanged and over-capacity publication is refused without
truncation; raised local storage does not authorize a larger transfer or automatic upload.

## Sensor step timing — December 28, 2026

Companion **0.11.5 (31)** retains observed sensor step intervals in its private step
database under the existing counting consent. Actual first/last event times are grouped
by minute, with at most 1,500 intervals per source/day. The timed counter checkpoint and
daily revision are saved atomically. Existing histories and source identities survive the
schema 3 upgrade; missing historical timing is never reconstructed. Intervals join daily
step reports only through existing approved transfer/sharing paths and inherit the report's
retention, deletion, masking, lock and export behavior. No permission or network authority
is added. Delayed batches and uncertain boundary differences do not imply exact step times.

## Approximate travel observations — December 28, 2026

The companion may retain imprecise GPS and Android network-provider estimates during
explicit travel recording, under the same location permission and sharing opt-ins.
Automatic network fallback is on by default and can be turned off in Travel settings.
No new SDK, reverse geocoding, background-location permission, boot recording or Hub
server is added. Android's location provider may use its own network location service.
Provider/accuracy are preserved and approximate points stay distinct from precise GPS
route lines in review/export. Existing private-file lifecycle, masking, lock, deletion,
retention and transfer safeguards apply; display selection never rewrites observations.

## Workspace presentation — December 27, 2026

The native UI refactor adds no collector, database migration, provider permission, network
origin, transfer category or telemetry. News selection reads retained plain-text summaries;
message bodies retain explicit fetch and memory-only lifetime. Global Hide content uses
existing masking and saved privacy settings; lock prevents revealing content. News reader
text and feed-editor drafts clear when masked/locked. Section and shortcut navigation does
not refresh providers, contact devices or grant sharing. Existing device/source controls,
retention, deletion previews, map network gates and source attribution are retained.

Companion 0.11.1 changes theme and navigation only; steps, usage, playback and travel retain
separate collection and sharing consent. Shared-folder-only setup remains current. Extension
0.1.11 changes layout and styling only, with the same permissions and local helper protocol.

## Day timeline and statistics GIF — December 27, 2026

Day Replay combines existing approved app/site/phone intervals, step buckets and playing-media
history in device/source lanes. Scrubbing queries no device or provider and grants no new
collection authority. Daily-only records remain unpositioned. Masking and lock clear lane
records, tooltip metadata, device labels, current activity and statistics.

Explicit **Export day replay as GIF…** includes checked sources and can reveal executable
names, hostnames, phone package names, media titles/artists, device names, step counts,
scheduled/Activity facts and precise GPS observations. The confirmation covers these fields.
It runs locally without map tiles, geocoding, audio capture, embedded audio or automatic
upload. A bounded immutable snapshot supplies built-in interval totals; incomplete timelines
or routes are refused. View/query changes and privacy transitions cancel unfinished output;
atomic publication preserves an existing target on failure. Finished plaintext GIFs have
their own lifecycle and are not erased by Hub deletion or masking. Existing source approval,
retention, sharing and deletion rules remain unchanged. Android is unchanged.

## Travel GIF export — December 26, 2026

Explicit Day Replay GIF export contains precise GPS travel in plaintext. It is generated
locally without map tiles, geocoding or automatic upload. A confirmation and destination
are required; incomplete exports are cancelled on privacy masking, view/range changes
or shutdown. Finished files have their own lifecycle and are not deleted by Hub masking
or source deletion. Display/export selection never rewrites original samples.

December 24, 2026 travel correction: Companion 0.10.3 prefers recent precise GPS
observations over competing network estimates. Windows Smoothed GPS, Day Replay
and local road candidates omit nearby network estimates from connected sections;
the summary distance excludes those detours. Recorded GPS, exact samples, retained
history, backups and full-history sharing/exports remain unchanged. No new collection
authority, provider or network request is added. See
[GPS and network-provider alternation](PERSONAL_HUB_LOCATION_HISTORY.md).

December 24, 2026: compressed backups retain the same private content as raw SQLite
backups and do not add encryption or network transfer. Local storage optimization
verifies byte-identical archive recovery before removing an unchanged original,
retains invalid/busy backups, and preserves all live history and deletion markers.
Repeated paused-refresh and automatic-sync success audits are sampled locally;
explicit actions, actual failures and conflicts retain their audit records. See
[Storage maintenance](PERSONAL_HUB_STORAGE.md).

December 22, 2026: separately approved shared-folder usage history can carry cached
website and phone app icons as fixed 32 × 32 RGBA pixels, once per item per snapshot.
Phone icons retain their original source/package identity. Companion 0.10.2 includes
at most 128 used-app icons in an upload; Windows independently limits website and
phone disk caches to 512 icons each (2 MiB per cache). Icons remain excluded from
database backups, JSON exports and diagnostics. Phone/source deletion clears that
source's derived icons; website deletion clears favicons; active database restore
clears both caches. Suppressed history cannot recreate icons. Mask/lock clears UI
icons and source mappings. Existing sync category, privacy and network gates apply.
Android queries launcher visibility only to resolve packages already in usage; it
does not enumerate installed apps. Extension 0.1.10 uses the current page URL only
inside the browser's local cache lookup and clears it on navigation/pause. No website
or icon service is contacted and full URLs never enter Hub.

January 1, 2027: Hub also keeps Windows app icons on this PC, so past days still show them
after a restart. Up to 512 icons live in `app-icons` in the data folder as 32 × 32 RGBA pixels
under hashed executable names. They come from programs Hub records, Windows' App Paths list and
the Windows folder; Hub does not search the disk or contact any service. Excluded apps are not
saved from recording. Confirmed app-history deletion and active database restore clear the
folder. These icons are not synced, backed up or exported. Masking and lock clear them from the
screen. The website icons and phone names described below now also appear in Daily overview,
Weekly review, Day Replay and Listening history.

December 16, 2026: website rows can show favicons from Chromium's local cache through
extension 0.1.9's `favicon` permission. No website or third-party icon request is made.
Only 32 × 32 RGBA pixels and their already-eligible hostname cross the local helper;
page/icon URLs stay out of Hub. Up to 512 icons live in a separate, private local cache,
outside backups, exports and diagnostics; the December 22 update permits pixels in
separately approved usage sync. Masking/lock suppress capture and clear
the UI cache. Confirmed website-history deletion and active database restore clear
persisted favicons; full data-root deletion removes them too. See
[Website favicons](PERSONAL_HUB_BROWSER_TIME.md#website-favicons--december-16-2026).

## Direct media-session observation — December 15, 2026

[Listening history](PERSONAL_HUB_LISTENING_HISTORY.md) describes the default-off Windows
and Android collectors, exact metadata, limits, separate sharing consent and deletion.
Android requires broad OS notification access, but Hub only queries media controllers and
does not implement notification-content callbacks. No audio is captured. Windows privacy
mask/lock invalidates sampling; restored backups leave recording off. Exports/backups include
history and remain independent copies. Phone deletion turns recording/sharing off; previously
delivered PC copies require deletion on the PC. Playback can include videos/podcasts and
does not prove audible listening.

December 14, 2026 road-matching follow-up: Travel history defaults to local GPS display
smoothing, with an original Recorded GPS view. **Snap to roads and paths…** explicitly
downloads OpenStreetMap road geometry from `https://overpass-api.de/api/interpreter` for
a padded area rounded outward to 0.01 degrees. The provider sees this area and the IP;
individual fixes, timestamps, source IDs and credentials are never sent. Matching runs
locally, with bounded responses/work and no disk cache or background polling. Masking,
lock, selection/record changes, hiding and shutdown discard the inferred display and
cancel pending work. Pause is checked before DNS/transport/reads and accepting results.
Native records, retention, sharing and observed distance remain unchanged. Explicit
GeoJSON export contains the selected display, labeled as recorded, smoothed or road-matched.
Day Replay smooths only revealed points and makes no new network request. See
[road matching and GPS smoothing](PERSONAL_HUB_LOCATION_HISTORY.md).

December 14, 2026: Companion 0.8.6 requests locations about every ten seconds, or five
with the existing more-frequent preference, while travel recording is explicitly active.
This can retain more precise location samples and use more battery/storage. Existing
90-day/100,000-sample phone bounds, opt-ins and private sharing remain enforced. Windows
breaks route lines across gaps over one minute or fixes worse than 50 metres without
changing stored coordinates. No routing provider receives the track and no missing path
is reconstructed. See [Location history](PERSONAL_HUB_LOCATION_HISTORY.md).

December 13, 2026: Device sync saves per-device snapshot IDs and creation times locally after
a successful folder exchange. This bounded operational metadata is included in database
backups and excluded from shared preferences and JSON exports. Display reads the local cache
without folder or network access; masking and lock clear its table. Selecting a different
folder clears the cache, and the next successful exchange replaces it with the shards then
present. It adds no collection, permission, transfer format or Android change.

December 12, 2026 shared-folder-only update: current phone setup uses the shared folder in
[Desktop, laptop and phone](PERSONAL_HUB_DEVICE_SYNC.md). Metrics → Shared folder replaces
Devices and transfer. Registration, pairing, per-source upload permission controls and paired
desktop review are retired from the current UI; LAN/cloud automatic delivery no longer starts.
Existing source identities, history, credentials and backend compatibility remain local. Folder
imports require the phone share choices and matching PC history categories. Companion 0.8.5
(versionCode 17) fixes slash-containing step hashes, and Windows reads verified 0.8.4 hashes.
Older transport setup instructions below describe the previous releases.


December 12, 2026: Combined metrics are local projections of existing approved history.
Saved names, source selections and Daily overview card preferences stay in this PC's
settings and database backups; they are not shared preferences. Totals and per-source
contributions are computed from native records, without another stored copy, new collection,
device contact or permission. Native retention, revision and deletion controls still apply.
Masking and lock clear the editor, names, source identities, breakdowns and daily cards.
See [Combined metrics](PERSONAL_HUB_METRICS.md#combined-metrics--december-12-2026).

December 10, 2026: Day Replay is a read-only local projection over existing Activity,
app/site intervals, metrics, phone daily totals, travel and optional cached schedules.
It stores no combined history, initiates no collection/refresh/transfer, and does not enter
notifications, provider requests or diagnostics. Masking and lock clear replay facts,
statistics, routes and online renderers. The default coordinate overview makes no network
request; street tiles remain an explicit action under network pause and visibility gates.
Coordinates are not geocoded and no movement mode, address, sleep or missing activity is
inferred. Step buckets belong to the existing source/day report and follow its approval,
revision, retention, deletion and opt-in sharing rules. Daily-only phone values retain
their source reporting date/timezone and cannot be accumulated within the day.

November 30, 2026 shared-device extension: [Desktop, laptop and phone](PERSONAL_HUB_DEVICE_SYNC.md)
adds separate, initially off folder-sharing choices for PC/phone usage, metrics, precise travel
and Places/visits. Schema 22 preserves native histories and content-free ownership/deletion
metadata; schema 23 adds origin labels for tasks, calendars, Activity, reflections, Places and
visits. Imported source registrations are history-only; collection permissions and credentials
never replicate. Optional automatic sync saves its passphrase only in the local DPAPI vault,
bound to folder, protection and profile, and pauses before access on lock, masking or network
pause. Companion 0.7.0 can send retained phone app totals with separate phone and PC approval
through existing LAN/encrypted cloud delivery. Revocation clears PC receipt permission. Copies
already delivered and backups require their own deletion. This supersedes the older manual-only,
phone-local and shared-history exclusions below only for explicitly enabled categories.

November 30, 2026: [Companion desktop review](PERSONAL_HUB_MOBILE_WORKSPACE.md) adds
separately approved reading of bounded Tracking/Logging display data, including private
writing, message previews, app/site usage and geographic coordinates, over the existing
pinned LAN receiver. Downloads/drafts/capture queues use Android Keystore encryption
and disabled backup; downloaded pages expire after seven days. Separate append-only
capture approval permits new tasks, progress and reflections. Lock, masking and network
pause block this boundary. Revoking access prevents future transfers; clear downloaded
data on the phone to erase existing offline copies. This is an explicit exception to
older local-only usage/Places/Logging transfer statements below, and adds no shared-folder,
provider-relay or internet-relay transfer by that workspace feature. Phone screen-time delivery
uses the separate permission described above.

November 28, 2026: opt-in encrypted companion cloud delivery extends the earlier file/LAN-only boundary for steps and separately approved travel. A user-hosted HTTPS relay stores ciphertext for up to 30 days; its operator sees IP addresses, sizes and timing, but receives no content keys. Separate per-source upload/read credentials, authenticated PC import receipts, DPAPI/Keystore key storage, pause/lock gating and cellular/VPN opt-in apply. Local JSON export, shared-folder/provider relay and phone screen-time boundaries remain unchanged. See [encrypted cloud relay](PERSONAL_HUB_CLOUD_RELAY.md) for pairing-secret risks, retention, deletion and hosting.

Personal Hub is local-first and uses a data, credential, process, installer, and update
boundary independent from Local Assistant. Provider content and model output are treated as
untrusted. Personal Hub 1.0 has no AI model integration.

## Data categories

Android companion app screen time is a separate, initially off opt-in requiring Android
Usage access and **Enable screen time**. Daily package/duration totals, app
sessions, exact unlock times, exact app-switch times with the app opened, and the current
activity checkpoint remain in a private phone database, retained for 30 days and excluded
from Android backup/device transfer. No screen content, text, URLs or notification bodies
are read. Pause skips future time; confirmed deletion clears history and pauses recording.
Phone screen-time delivery requires separate phone and PC approval. Forwarding received totals
to other PCs additionally requires usage sharing there. APK-distribution Drive and providers
never receive these totals.
See `PERSONAL_HUB_ANDROID_SCREEN_TIME.md` for collection, revocation and accuracy behavior.

Browser site recording starts with Hub by default on Windows, with a separate visible
startup opt-out. Its Chrome/Edge/Brave extension still requires explicit enablement and
browser permissions. It reads the
active tab address transiently and sends only its hostname through a local native-messaging
helper. No full URL, title, page content or history is retained. Hostnames and intervals are
private data included in backup/export. Explicit usage sharing may copy intervals to other PCs;
browser settings remain local. Provider relay, Metrics and logs exclude these intervals.
Masking hides presentation; lock, restore and shutdown revoke recording. See
`PERSONAL_HUB_BROWSER_TIME.md` for permissions, mailbox expiry, exclusions and deletion.


Task focus timers start only on explicit Start / resume. Their saved progress is local to this
device, included in database backups and explicit JSON exports, and excluded from sync and
provider requests. Masking hides timer content; lock pauses counting. Duration logging is a
separate per-task opt-in, off by default. Saved whole-minute duration entries follow normal
Activity retention, deletion, backup/export and explicitly enabled shared-folder sync. Task timer
settings follow task sync, but do not cause a receiving device to start timing. Timers do not
inspect apps, keystrokes, or whether the user is working. See `PERSONAL_HUB_TASK_TIMERS.md`.

Screen time starts with Hub by default on Windows. A visible **Start recording when Hub
opens** preference saves a startup opt-out immediately; an existing saved false preference
is preserved. Pause controls stop the current session without changing startup choices.
Windows collection reads foreground executable basenames and input idle time
every five seconds, and also when Windows reports a different foreground window, so it can
save the exact time of each app switch and the app switched to. It never reads window titles, typed text, screenshots or browser URLs.
Idle/lock/unavailable samples and interrupted sampling leave gaps. Records and local app
rules/exclusions stay in Hub's database, retained until explicit deletion, included in backup,
restore and explicit JSON export. Usage sharing may copy intervals and switch times to other PCs;
recording settings remain local. Provider relay, Metrics transfer, audit payloads, logs and diagnostics
exclude this history. Privacy masking hides
history and controls; session lock also suppresses collection. Tray start/pause is independent
from network pause. See `PERSONAL_HUB_SCREEN_TIME.md` for accuracy and deletion semantics.

Places and dated visit history are Hub-native local data in schema 15 (`hub_places` and
`hub_visits`). They are kept until explicit deletion, participate in database backup/restore
and JSON export. Separate Places sharing may exchange them through the shared folder;
the provider relay excludes them. Deleting a
place explicitly deletes its visits; individual visits can also be deleted. Ordinary
retention and completed-task cleanup do not affect either table. Full data-root deletion
removes them with the rest of the Hub database.

The online Places map contacts only `tiles.openfreemap.org` for style JSON, tile metadata,
tiles, glyphs and sprites while the page is open and networking is allowed. It sends an
application User-Agent but no saved names, notes, visit dates, cookies or credentials.
Requests reveal the viewed geographic area and client IP to OpenFreeMap. The map center and
home view are private device-local settings. No geocoding service or geolocation API is used.
Native place editing and visit history remain available offline.

Bundled MapLibre code executes in a dedicated off-the-record Qt WebEngine profile. The
browser cannot contact the internet directly or read arbitrary local files. A fixed-origin,
GET-only Python resource client enforces public-address checks, no redirects, byte/time
bounds, four worker threads and a 32 MB memory cache; there are no background downloads.
Network refresh pause gates requests before DNS/transport. Leaving Places, hiding
the app, masking, lock and shutdown cancel pending work and close the renderer. Already
started requests unwind within bounded reads/timeouts. Masking clears native visible content
and rejects open place/visit dialogs. Tiles and browser history are not stored on disk or in
backups/exports. Attribution links open only through the user's Map credits action.

| Category | Examples | Location and lifetime |
| --- | --- | --- |
| Hub-native local data | tasks, lists, tags, Activity, reflections, settings, feed subscriptions, watch definitions, Inbox state, imported and manually created calendar items, linked event changes, and provider-task deletion markers | Hub SQLite database under `%LOCALAPPDATA%\PersonalHub`; retained until explicit deletion or configured cleanup |
| Retained remote summaries | feed entries, watch observations/alerts, selected message headers/previews | Hub SQLite database; bounded by age and count |
| Memory-only provider content | connected-calendar snapshots on a normal local/collector device and explicitly opened message bodies | Process memory only; cleared on lock/clear/shutdown/exit |
| Received provider relay content | selected calendar events, message summaries, feed entries, watch observations and alerts | Hub database on the consumer device; calendar relay cache expires after at most 30 days, other rows follow their configured retention |
| Provider-canonical data | Canvas calendar items, calendar events, email, Slack messages, and public pages | Remains at the provider; Hub read adapters do not mutate it |
| Credentials | OAuth access/refresh tokens, the private Canvas iCalendar URL, or optional integration token | Hub-only encrypted vault/DPAPI namespace until disconnect |
| Operational metadata | source state, last success, safe failure class, notification claims, audit event type | Hub database/log boundary; no titles, bodies, tokens, or raw provider errors |
| Backups | Hub SQLite data and non-secret state | User-selected or Hub backup directory; ordinary backups exclude credentials |
| JSON exports | bounded visible local data and retained summaries | Explicit user-selected file; excludes credentials, data paths, message bodies, and calendar snapshots |
| Shared-folder sync shards | Hub-owned local state, plus separately selected provider snapshots when relay mode is enabled | User-selected shared folder; device sync shards and the single collector relay shard are encrypted by default, or plaintext with explicit No passphrase selection |

Local Assistant has a different default data root, `assistant.db`, vault namespace, mutex,
startup value, executable, installer ID, and update channel. Hub path validation rejects an
overlap with the default Local Assistant database/data root.

## Default retention

- Activity and reflections: keep until explicitly deleted. Completed-task cleanup and ordinary
  summary retention never remove them. The separate Logging history control previews counts
  before an explicit age-based deletion; it does not silently enable automatic expiration.
  Both tables are in SQLite backups, restores, explicit JSON exports, and full local-data
  deletion. Protect exports and backups as private writing.

- Inbox: 90 days for cleanup-eligible history, configurable from 1–365 days.
- Audit metadata: 30 days, configurable from 1–365 days.
- Feed entries: 30 days and 500 items per subscription by default; configurable within
  enforced bounds.
- Watch observations: 90 days and 500 observations per watch by default; full pages are not
  persisted.
- Message summaries: 7 days and 500 summaries per source by default. Retention 0 is
  session-only; the maximum is 30 days.
- Message bodies: never stored in the database, cache, backup, audit, log, or notification.
- Completed tasks: retained until user deletion by default. The optional **Remove completed
  tasks after due date** setting removes only completed tasks whose due time/date has passed;
  tasks without due dates, open tasks, future-due tasks, and archived tasks remain. The first
  completed task in an active recurring series is retained as its schedule anchor.
- Connected-calendar snapshots: memory only. Explicitly imported local calendar items are
  stored in the Hub database until the user removes that import. In consumer mode, received
  calendar snapshots are stored locally for up to 30 days and then removed.
- Calendar event completion state: not stored. Provider snapshots remain memory-only, while
  completion for due-dated to-do items is stored on the underlying local task record.
- Credentials: until disconnect, encrypted for the current Windows user.

The optional completed-task cleanup runs during local maintenance at startup and on its
minute schedule, including while offline. Other retention cleanup is bounded, transactional,
and scheduled once per local day. The newest watch observation remains as a transition baseline
when older watch history expires.
Clearing local summaries or uninstalling with data
deletion does not delete or change provider-canonical email, chat, calendar, or webpage data.

## Collection limits

Android paired-LAN auto sync is enabled by default in LAN mode with a saved 15/30/60 minute
interval. It checks Wi-Fi/Ethernet before credentials/DNS/transport and skips cellular/VPN.
It sends only queued approved metrics and separately enabled travel through the existing
private-address, pinned-TLS receiver. There is no LAN discovery, internet relay or new data
scope. Snapshot mode and auto-sync off prevent automatic uploads; manual transfer remains
available. Windows receiver startup restoration is an explicit, initially off choice using
the saved private address and port. Stop disables startup; network pause/lock suppress the
listener. Saved credentials survive restarts with their existing encrypted storage.
In-flight requests retain their bounded completion behavior; later batches recheck transfer
mode, automatic-transfer permission and local connectivity.

Remote access is outbound and explicit. Only enabled sources and configured calendars,
folders, channels, queries, feeds, or exact public URLs are selected. Requests
have fixed provider endpoints or validated exact origins, concurrency and pagination limits,
response size/time bounds, cancellation, refresh floors, and safe backoff.

Direct feed/watch URLs are checked before DNS/transport use and across redirects. Private,
loopback, link-local, multicast, credential-bearing, or unsafe-scheme targets are rejected by
default. RSS XML disables external entities/entity expansion. Watched HTML is parsed as inert
content and cannot execute scripts, submit forms, automate login, or alter Hub settings.

## Minimum permissions

- Google Calendar: `https://www.googleapis.com/auth/calendar.readonly` by default; optional
  `https://www.googleapis.com/auth/calendar.events` only after explicit sync opt-in and
  reauthorization.
- Outlook Calendar: `Calendars.Read`.
- Gmail: `https://www.googleapis.com/auth/gmail.readonly`.
- Outlook Mail: `Mail.Read`.
- Slack: only the selected subset of `channels:history`, `groups:history`, and `search:read`.
- Canvas Student: private HTTPS iCalendar feed only; no Canvas API or OAuth scope.

Read adapters retain their exact read scopes. A separate Google sync path can insert and
patch individually selected local events, only during an explicit **Sync Google** action.
It uses fixed HTTPS endpoints, bounded JSON, redirect rejection, stable retry identities,
linked-event ownership markers, and version preconditions. It cannot send invitations,
respond to events, delete remote events, or modify unlinked events. Mail send, reply, draft,
label, move, delete, Slack post/reaction/upload, form submission, and purchase operations
remain unavailable.

Manually created calendar items and linked Google changes are stored with local imported
calendar items in the Hub database, backups, and explicit exports until local removal.
Google event IDs, calendar IDs, version markers, and sync fingerprints are device-local
settings; they contain no tokens or copies of notes. The provider event write scope is broader
than the app's linked-event policy and is shown at Google consent. Disabling sync or pausing
network refresh prevents credential and provider access by the sync path. Conflicts preserve
both local and provider versions until the user chooses a resolution. Google removal retains
the local copy and
stops its outbound sync; local removal or stopping sync retains the Google copy. Ordinary
provider snapshots remain memory-only. Shared-folder sync includes the local item, but
excludes these Google bindings and credentials, so receiving another device's item does
not authorize provider writes.

Canvas iCalendar paths contain bearer-like calendar tokens. The full URL is encrypted in the
Hub vault and excluded from ordinary settings, logs, diagnostics, and exports. Canvas event
titles, descriptions, locations, and safe event links become local task fields. Refresh updates
those local tasks but never submits, edits, or completes work in Canvas. Disconnect deletes the
saved feed URL and retains the already-created local tasks. When a completed past-due Canvas
task is removed by the opt-in cleanup setting, Personal Hub retains only a safe,
provider-scoped deletion marker so a later refresh cannot recreate the local task; the marker
does not change Canvas data. Cleanup also removes eligible local tasks from other sources, but
does not modify any provider-canonical data.

## Credentials and OAuth

Desktop OAuth uses PKCE, a short-lived authorization TTL, exact state verification, and exact
approved scopes. The verifier and authorization state are memory-only. OAuth and integration tokens
are written only to the `PersonalHub` vault namespace; production Windows encryption uses current-user
DPAPI. Raw tokens, authorization codes, provider payloads, client secrets, and credential-
shaped strings are excluded from diagnostics and error messages. Ordinary database backup
does not include the secret vault.

The explicit JSON export includes user-visible local content, including imported calendar items,
and retained remote summaries, so
users should protect it like any personal-data export. It never reads the secret vault or the
memory-only message-body and connected-calendar snapshot caches. A consumer's local backup may
include its received provider relay cache and content already imported into the bounded message,
feed, watch, and Inbox repositories.

## Shared-folder sync boundary

Weekly review reads existing local Activity, Reflection, app/site usage and approved metric
history. It adds no collector or provider request. Its metric choices are device-local.
Review values are computed rather than stored as duplicate histories; existing source
deletions are reflected on refresh. A weekly draft is an ordinary dated Reflection with the
same backup/export, explicit deletion and separate reflection-sync opt-in. App/site and metric
history remain excluded from shared-state sync and provider relay. Masking/lock clear review
details and visible writing, preserving a failed-save draft only in memory for recovery.

Activity is Hub-native local data and participates only when shared-folder sync is
explicitly enabled. Reflections require the separate **Include private reflections in
shared-folder sync** choice on each device and are excluded by default. That permission is
device-local and never copied as a shared preference. Opted-out devices neither receive nor
republish reflection content nor treat its absence as a deletion. Disabling reflection sync
does not remove copies already shared with other devices or their sync shards. Both
Logging record types remain excluded from provider APIs, provider refreshes, and the provider
collector relay, regardless of selected relay categories. Titles, notes, and reflection text
never enter operational logs, audit metadata, diagnostics, or notifications. Masking/lock hide
the Logging pages and clear visible writing controls after flushing local drafts.

The optional **Sync across devices** feature uses a user-selected folder as a file transport.
Each device writes its own bounded local-state shard beneath `.personal-hub-sync`; the snapshot
is encrypted with a passphrase-derived Scrypt key and AES-256-GCM. Manual operations hold the
passphrase for that operation. Explicit automatic-sync setup instead protects it in the local
Windows vault, bound to folder/protection/profile. The default is **Passphrase encryption (recommended)**.
An explicit **No passphrase (unencrypted)** choice writes plaintext local-state and relay
bundles: anyone with folder access can read or modify them. Schema, identity, size, retention,
and collection checks still apply, but plaintext has no authentication or confidentiality.
This includes Activity and separately opted-in private reflections. The protection choice stays
device-local; an empty passphrase never opts out of encryption. Every device must select the
same protection; changing protection requires a new shared folder. Existing files and cloud
version history are not converted or erased. The folder may be local, removable, SMB-backed, or managed by
a cloud file provider, but Personal Hub does not operate a hosted sync account or inbound
listener.

The local-state snapshot may contain local task lists and tasks, explicitly imported calendar
items, feed subscriptions, watch definitions, and an allowlisted subset of shared preferences
and view state. It never contains vault credentials, OAuth tokens, provider connection metadata,
provider snapshots, message summaries or bodies, feed entries/read state, watch observations or
alerts, Inbox history, or private iCalendar feed URLs. The shard filename contains only a
random device identity; user records use the selected protection mode.

Local-state sync pairs devices to one Hub profile and merges with deterministic UTC last-write-wins
rules. Durable tombstones carry deletions and equal-time payload conflicts are counted. Malformed,
wrong-mode, wrong-passphrase, or foreign-profile shards, and encrypted shards that fail
authentication, are rejected before that merge is applied.

An optional **Provider collector** role publishes one separate `provider.relay`
shard. The user selects the role and the calendar, message-summary, feed-entry, and watch-result
categories to share. The collector publishes its existing bounded snapshots during an explicit
**Sync now** action. A consumer reads the shard and caches the validated data locally. Consumer
mode forces provider networking off, including Google event writes, and the consumer can keep
using its most recent received snapshot while the collector is offline. That information is
marked stale and expires after at most 30 days. The collector only needs to be online when it
must refresh providers and publish an update. For a cloud folder, its sync client must upload the
new shard; consumers need the folder client to download it.

An explicit collector selection takes over this stable publication during the next permitted
sync; a previous collector follows the new owner as a consumer on its next sync. Role selection
does not access the folder. Pending changes and transfer metadata stay local. Legacy per-device
relay files are validated before migration and retained as one `.retired` copy per device in
the same shared folder with their original protection. Retired copies remain private shared
content and follow the folder provider's retention policies. Malformed, foreign-profile or
wrong-protection files are preserved, not replaced. See
[Changing the provider collector](PERSONAL_HUB_DEVICE_SYNC.md).

The relay may contain selected calendar titles, locations and links; message sender, subject,
preview and provider deep link; feed entry title, author, summary and link; and bounded watch
values and alerts. It never contains OAuth tokens, vault material, provider connection metadata,
full message bodies, private iCalendar feed URLs, or Google event-write bindings. Local `.sync`
shards continue to exclude provider caches and message content. Data in `.relay` uses the same protection as local-state shards. Anyone with shared-folder
access and the passphrase can read encrypted data; folder access alone can read or modify
no-passphrase data. The shared-folder provider's
account permissions and retention policies remain outside Personal Hub's control, so users
should protect the folder as they would any personal-data export.

## Display and notifications

Privacy masking hides sensitive calendar, message, and Inbox fields. Session lock overlays
the content area, clears memory-only message bodies, and can pause network work. HTML message
bodies become bounded plain text; remote images, scripts, forms, embeds, and active links do
not render. Valid HTTP(S) links are shown inertly and open only after an explicit action.
Message categories are computed locally from bounded provider labels/categories and the already
retained sender, subject, and preview; choosing a category never changes provider mail. The
count-only attention notice at the top of the Hub window contains no provider subject, sender,
preview, or body, is held only for the current process session, and is never written to Inbox.

Windows notifications use durable, content-free delivery claims. Immediate watch alerts and
task reminders are handed to the Hub tray only after the enabled setting and local quiet hours
are evaluated. When masking or session lock applies, fixed generic text replaces the sensitive
title and summary. Delivered, unavailable, and policy-suppressed outcomes are recorded without
notification content; quiet-hours suppression never erases the durable Inbox item. Claims are
deduplicated across restart. The in-app message attention notice follows the separate
session-only behavior described above and does not use durable notification claims.

## Network refresh pause

The session-only **Pause network refresh** control is checked before token retrieval, DNS, HTTP,
map, or provider adapter work. Local tasks, retained summaries, and the Inbox remain usable.
Last-good memory snapshots can be marked paused or stale. Resuming allows later refresh; it does
not replay every missed interval. The pause resets on restart. An explicit sync through a
user-selected shared folder remains a local file operation when that folder is reachable; it
does not create an automatic network relay or bypass provider/network gating. Physical loss of
connectivity is reported separately as an offline or disconnected source state.

## Deletion and uninstall

Users can clear Hub message summaries without mutating provider content. Disconnect removes
the Hub-scoped credential according to the connector policy. The Personal Hub uninstaller
always removes its binaries and startup value and presents an explicit choice:

- preserve the Hub data root for a later reinstall; or
- delete Hub settings, tasks, retained summaries, watch history, credentials, logs, and
  backups.

Silent uninstall preserves data unless explicitly given `/DELETEUSERDATA=yes`. Installer and
uninstaller logic never names or deletes Local Assistant artifacts.

## Logs, diagnostics, and telemetry

Diagnostics contain application/schema versions, source identity, state, last-success time,
bounded counts, and fixed safe messages. They exclude task notes, event titles/locations,
message subjects/previews/bodies, feed/page content, URLs containing credentials, and raw
exceptions. Telemetry is local-only; there is no default remote telemetry channel.

## Updates and supply chain

The update boundary accepts only the `personal-hub` product on the
`personal-hub-stable` channel, validates a bounded credential-free HTTPS manifest, verifies a
trusted Ed25519 signature, rejects downgrade/schema incompatibility, and verifies artifact
size and SHA-256 before staging. Apply and rollback touch only `PersonalHub.exe` and
`PersonalHub.previous.exe`. Release tooling produces checksums, a CycloneDX SBOM, release
manifest, and SLSA/in-toto provenance. Public releases also require Authenticode and external
release-key signatures.

## Current evidence boundary

Deterministic tests use synthetic provider-shaped data and ephemeral cryptographic keys. They
do not prove a real Google, Microsoft, or Slack tenant/test instance; possession of a
production signing key; a 24-hour elapsed tray soak; or a clean-VM user experience. Those checks are mandatory in
`PERSONAL_HUB_RELEASE_RUNBOOK.md` and must not be inferred from offline test success.

## Personal metrics

November 24, 2026: optional travel recording adds separately consented Android foreground
location collection, a private phone queue and day/week review in Metrics → Travel history.
Phone uploads default off; the PC requires a separate location permission for each registered
device. History is excluded from shared sync, provider relay, diagnostics and notifications,
and included in private database backups and explicit local JSON export. Default retention
is 90 days on each device, independently; the PC permits 1–365 days. Explicit period deletion
clears coordinates/timestamps and retains opaque replay-suppression identities. Mask/lock
clears route presentation and closes maps. The optional online basemap reveals its viewed
area to the tile provider; the offline coordinate preview sends nothing. See
`PERSONAL_HUB_LOCATION_HISTORY.md` for consent, accuracy, encryption and deletion behavior.

Steps and custom readings are private local data retained until explicit deletion. Metrics
can arrive only through approved file imports or the explicitly enabled paired LAN receiver.
Network pause and lock stop the receiver. Masking hides values and enrollment secrets.
Metrics are included in database backups and explicit exports, and excluded from operational
diagnostics, existing shared-state sync, and provider relay. Revocation stops future ingestion;
deletion retains opaque suppression identities to prevent replay. Android retains its own
Health Connect originals and queued readings. See PERSONAL_HUB_METRICS.md for details.
Deleting a registered device requires confirmation and removes its PC pairing credential,
metric and travel payloads, location permission and primary-source assignments. The device
disappears from source lists. A generic revoked identity and record suppression markers
remain to block old imports; registering it again requires explicit registration and pairing.
Phone data, exported files and existing backups retain their separate copies.
Personal Hub Steps 0.2.0 can also count through the phone's step sensor with explicit
physical activity permission and a visible foreground counting service. It requests no
location or body-sensor access. Phone counts, sensor baselines and Health Connect history
use separate app-private databases and source identities. Device backup is disabled; paired
credentials use Android Keystore encryption. Phone data leaves only by explicit export or
enabled paired LAN transfer. See PERSONAL_HUB_ANDROID_STEPS.md for accuracy and deletion.


November 15, 2026: recording indicators show generic app/site status in the tray and
extension toolbar. They never show executable names, hostnames or page content. Tray
last-save times are hidden during masking/lock. The expiring local browser lease includes
a SHA-256 digest of the current confirmed browser/hostname identity and a save timestamp
so a helper response can confirm a matching checkpoint without returning that identity.
This lease is removed on pause/lock/exit and stays outside exports, sync and diagnostics.
Extension status storage contains fixed descriptions, a state and a response timestamp;
no hostname is stored there. Masking continues collection; lock revokes browser recording.

November 22, 2026: app and website categories use a bundled local list and explicit user
overrides. Categorization makes no network or AI requests and collects no extra data.
Category overrides stay with device-local recording settings, inside database backups and
explicit exports, outside shared sync and provider relay. Privacy masking and lock clear
the category editors along with usage details.

Extension 0.1.6 adds bounded daily hostname totals and focused-site time to the expiring
local lease and native response for display. The toolbar shows duration with no hostname;
the popup displays the top eight hostnames, their time/share, an Other subtotal and the
focused hostname's daily time. These details stay in worker memory, never extension
storage. Privacy masking removes the usage payload from the lease immediately; the next
heartbeat clears it from the browser. Idle, focus loss, ineligible pages, pause,
disconnect and expiry also clear the display. No new collection scope or network request
is introduced; the lease remains outside backups/exports, sync and diagnostics.
