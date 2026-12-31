# Day Replay feature plan

## Phone sensor replay — December 28, 2026

Companion **0.11.5 (31)** supplies observed sensor intervals through the existing metrics
v2/shared-folder contract. Adjacent observations ending within the same UTC minute are
grouped with actual endpoints; batched or recovered same-day differences retain their full
interval. The existing source counter adds each interval only at its end. Daily totals,
source separation, timing-duration details, **Incomplete** coverage and GIF behavior already
support this detail without a Windows schema or application update. Existing daily-only
history and differences whose times cannot safely be established remain unpositioned.
See [sensor timing semantics](PERSONAL_HUB_ANDROID_STEPS.md).

## Weak-signal observations — December 28, 2026

First location fix navigation includes approximate observations. Precise GPS still forms
route lines, while weak GPS and network fallback appear as isolated gray points with
source/accuracy labels. Replay uses a fresh precise fix preferentially and shows approximate
coverage when that preference expires. The current online-map marker includes its reported
uncertainty circle. Approximate-only days can be exported as GIFs; provider switches do not
create route lines or increase precise GPS distance. Original data, visibility/privacy,
retention and bounded export behavior remain intact. See
[the location specification](PERSONAL_HUB_LOCATION_HISTORY.md).

## Readable daily review — December 27, 2026

Cursor totals use compact cards with human-readable durations. Unavailable timing stays
an em dash with an explicit label. **Now**, **App breakdown**, **Day totals** and **Sources**
tabs replace the repeated paragraphs. Day totals are ranked within their units and remain
separate from cursor totals. Select a row for its exact value, original device/source,
reporting timezone and timing/coverage caveats. Tables scroll independently and retain
keyboard selection as the cursor advances. Timeline records are collapsed initially;
**Show records** reveals the existing paginated list, exact selected-record details and
source activation. Source filters, playback, maps and GIF behavior are unchanged.

All new rows, selected details, card tooltips and counts clear on masking or lock. The
layout adds no queries, collection, migration or network access. Synthetic screenshot
evidence is local under ignored `.benchmark-data/daily-overview-layout/`.

## Device timeline and statistics GIF update — December 27, 2026

Day Replay includes full-day visual lanes by device and source, independent of the
paginated chronological detail list. Click or drag the axis to scrub; Left/Right move
one minute, Page Up/Down one hour, and Home/End select day boundaries. Hover shows exact
times, offsets and metadata. The cursor shows observed apps, websites and playing media
on each device, plus cumulative source counters and the top twelve app/site contributions.
Existing source checkboxes also choose GIF content. Device names use local aliases.

Phone app intervals already supplied by current companions now participate in replay and
cursor app totals, including across source/display timezone differences. Daily phone totals
and any untimed remainder retain their source date/timezone and are never assigned times.
Steps advance only at completed bucket ends, separately per source. Phone sensor sources
that supply only daily totals remain day-level values. Playback identifies observed playing
state, which does not establish device interaction or audibility. This update changes no
collector, Android app, schema, permission, sharing contract or network behavior.

**Export day replay as GIF…** works without travel. Checked sources produce a 1280×980
animation of the complete local day, counters, device/media observations, usage breakdown,
day-level values and any offline GPS route. Short sessions and completed buckets receive
frames when the 160-frame default budget permits; dense days necessarily sample observations.
The file shows at most seven counters/current observations, eight timeline lanes, six ranked
app/site contributions and two daily values at once, explicitly labeling overflow. Full
details remain in Hub. The standalone travel-only CLI retains its 800×520 GPS animation.

Visual lanes use a fair 10,000-record provider budget plus up to 1,000 Activity/calendar
facts. Full cursor counters remain independent of that budget; a partial timeline is labeled
and cannot export as complete. Route truncation also prevents export. Export snapshots
freeze built-in interval statistics, so background rendering does not repeatedly query usage
repositories. Export confirmation describes the selected private history; cancellation on
masking, lock, hiding, requery, source/date/timezone changes or shutdown preserves an existing
destination. No audio is embedded and no file is automatically uploaded.

The dated design and delivery notes below describe earlier behavior; this update supersedes
their daily-only phone replay and travel-only GIF descriptions.

## Travel replay update — December 26, 2026

Day Replay now has a replay-only timezone selector, First GPS fix navigation, a fixed
offline viewport, GPS-only route/marker selection and visible stale-position gap labels.
Export day travel replay as GIF writes a bounded offline observation animation in a
cancellable worker. It preserves pauses/gaps and refuses truncated days. Export requires
confirmation because the file exposes precise travel history. See the current
[location specification](PERSONAL_HUB_LOCATION_HISTORY.md). Earlier design text below
describes the original Hub-timezone default, which remains the initial selector choice.

- **Status:** Implemented December 10, 2026; physical-device and manual assistive-technology acceptance remain external checks
- **Product area:** Logging
- **Working name:** Day Replay

## Product goal

Let a person replay a day as a chronological, factual account assembled from the records
Personal Hub already has: completed tasks, computer and website use, phone app totals,
steps, recorded travel, optional calendar events, and saved reflections. Playback moves a
time cursor through the selected local day. A map reveals the recorded route as the cursor
advances, and time-aware statistics accumulate to that point in the replay.

Day Replay is a local review of existing data. Opening it must not start a collector, expand
a permission, or create a new transfer. The screen should show what was recorded, which
device or source supplied it, and how precise the timing is. Unobserved time remains a gap;
the app must not fill it with guesses.

## Recommended placement

Extend **Logging → Daily overview** into Day Replay. Reuse its selected-day navigation,
task summaries, usage charts, and reflection editor instead of creating a second daily
review destination. Preserve the existing route so saved navigation preferences and links
from Weekly review continue to work.

The page should contain:

1. The existing date controls, using the configured Hub timezone.
2. Play, pause, restart, speed, and scrub controls with a visible local-time cursor.
3. A statistics strip whose values update as the cursor advances. App and website time
   accumulate from recorded intervals; steps accumulate from timestamped step buckets.
4. A chronological timeline for events and intervals with recorded times.
5. A map when travel history is available. Reveal route samples only up to the replay cursor.
6. Existing task details, usage charts, and reflections, reachable from the replay.
7. Per-source visibility filters and clear data-coverage states.

Calendar events may appear as a separate scheduled layer. The interface must distinguish
scheduled items from observed or user-entered activity.

## Source coverage and presentation

| Source | Current record detail | Day Replay presentation |
| --- | --- | --- |
| Task completions | Timestamped Activity facts with saved title, list, and tag snapshots | A point on the timeline; open the task or Activity detail |
| Manual Activity and task timers | Logged time and optional duration; not every record necessarily has a start/end interval | Show at its recorded time. Show a duration band only when the source contains a true interval; otherwise show the recorded duration as a separate fact |
| Windows app use | Foreground app intervals | Timeline intervals and a separate app total |
| Browser site use | Hostname intervals | Timeline intervals and a separate website total. Keep separate from browser app time because the two measurements overlap |
| Android app use | Daily per-app duration totals | A phone usage summary by app, outside the exact-time timeline |
| Travel history | Timestamped location samples grouped into recording sessions, with accuracy metadata | Show a map when samples exist; reveal the sampled route up to the replay cursor, preserving session breaks, gaps, and accuracy |
| Steps | Current metric records provide a daily total with source reporting date and timezone | Extend ingestion with timestamped step buckets so the cumulative counter advances during replay. Until those records exist for a source/day, show its daily total as a day-level value rather than distributing it over time |
| Calendar | Scheduled events from connected calendars | Optional scheduled layer, visually distinct from observed activity |
| Reflection | User-authored dated entries | Keep the existing reflection editor and list for the selected date |
| Sleep | No sleep-session collection is currently part of Personal Hub; user chose to defer it | Show **Not tracked**; do not estimate sleep duration |

The first version assumes Android app usage remains daily totals, matching the current
companion transfer format. Those totals cannot be accumulated at exact replay times. Keep
them in a day-level phone summary; adding precise phone playback later requires session-level
records, their own bounded transfer contract, and changes to phone review and PC ingestion.

For step accumulation, extend the versioned metrics contract with bounded, revisioned
timestamped step buckets. Preserve daily totals for existing Metrics and Weekly review
consumers, and retain existing revision, duplicate, deletion, and transfer safeguards. At
replay time, add a bucket's count when its recorded interval ends; use a stepwise cumulative
counter and do not spread a bucket's count uniformly across its interval. Show the bucket
duration and source so users can understand the timing resolution. A source that only
supplies one daily total remains a day-level value until it provides finer data.

Recorded location samples describe positions and times. They do not by themselves identify
whether a person walked, drove, or used another travel mode. Use a label such as **Recorded
route** unless an approved source explicitly supplies a movement mode. Step totals can
provide context but do not identify the path taken.

PC app history stores app identifiers, and browser history stores hostnames. The replay
should preserve those current privacy limits: do not add window titles, page paths, queries,
content, screenshots, or history collection.

The map should use the existing offline coordinate overview by default, with no map-tile
request. An online street map remains an explicit user action under the existing network
pause and renderer-lifecycle controls. Do not geocode coordinates, infer addresses, or join
samples across recording sessions or gaps. As playback advances, reveal only samples at or
before the cursor and place the current-position marker at the latest revealed sample.

## Timeline and date semantics

- Store and compare timed events as timezone-aware UTC instants; render them in the selected
  Hub timezone.
- Clip intervals to the selected local date. A local day may contain 23 or 25 hours during
  daylight-saving changes.
- Keep a phone metric's reporting date and source timezone visible. Do not silently move its
  daily total to a different date when the Hub display timezone changes.
- Keep source records distinct. App time, website time, task durations, calendar time, steps,
  and travel are not a single additive measure of the day.
- At each cursor position, accumulate app and website time from the overlap of their recorded
  intervals with the selected day up to that cursor. This lets a counter advance during an
  active interval while preserving unrecorded gaps. Keep PC intervals and daily-only Android
  app totals visibly distinct.
- Accumulate steps only from timestamped source buckets whose recorded interval has elapsed
  by the cursor. Do not interpolate between buckets or infer step timing from a daily total.
- Reveal travel samples only as their timestamps are reached. Keep each recording session
  and each sampling gap distinct on the map.
- Give every item its source and device attribution and indicate whether timing is an exact
  event time, an observed interval, or a daily total.
- Distinguish **Not tracked**, **No records**, **Paused**, **Incomplete**, **Not shared to
  this PC**, and unavailable or disconnected sources. An empty result must not imply that a
  person did nothing.
- Keep timeline order deterministic when timestamps match, and retain links to the owning
  Activity, task, screen-time, metrics, calendar, or travel detail.

## Implementation

### 1. Define the projection and stat contracts

The typed, read-only day projection combines bounded records from the existing
repositories. A projected item should retain its stable source identity, source kind, source
and device, timestamp or interval, display label, timing precision, and a link or identifier
for opening the owning record.

Add a small stat-provider interface so the timeline and cumulative-stat strip do not hardcode
each metric. A provider declares a stable stat ID, label, unit, source/device, time
granularity, aggregation rule, permission and coverage state, and how to return values through
a replay cursor. Providers return timestamped events, intervals, or bounded time buckets;
day-level values declare that they cannot be accumulated within the day. Register the current
app/site and step providers first. Future sleep sessions or music playback can add providers
without redesigning the replay UI or merging their data into the core timeline model.

Do not persist a second copy of the combined timeline. Existing repositories remain the
sources of truth. Keep summaries complete even when timeline details use pagination or a
visible-item limit.

### 2. Add the controller and coverage states

Expose a controller method for a selected local day and its visible sources. Query each
source using its existing retention, permission, and deletion behavior. Return source
coverage alongside facts so the UI can distinguish an empty day from a source that is not
recording or has not been shared to this PC.

### 3. Extend the Daily overview UI

Add the timeline and source filters while preserving the current date controls, summary
cards, charts, Activity navigation, and reflection draft lifecycle. Use text and accessible
labels as well as color to identify source types. Support keyboard navigation and narrow
windows. Add playback controls and a map panel that follows the cursor when travel history
exists. Use the offline coordinate overview by default; opening the online street map must
use the existing explicit action and network gating.

### 4. Preserve existing privacy and lifecycle rules

- Respect each collector's existing local consent and each device-sync category's separate
  sharing choice.
- Never turn on collection, device sharing, or map network access when the replay opens.
- Keep the aggregate local. Do not send it through provider requests, the provider relay,
  notifications, diagnostics, or telemetry.
- Clear sensitive replay presentation on privacy masking and session lock.
- Let source-specific deletion and retention changes take effect in the projection without
  introducing a second retained copy.
- Preserve distinct origin-device attribution for records received from other Personal Hub
  devices.

## Delivery phases

1. **Contract and source audit:** Confirm record precision, source timezone, permissions,
   device attribution, and unavailable-data states for every source.
2. **Replay projection and stat interface:** Implement bounded read-only events, intervals,
   day-level values, deterministic local-day clipping, and cursor-based aggregation.
3. **Step resolution:** Extend the versioned metrics contract and its bounded import/transfer
   paths for revisioned timestamped step buckets. Preserve existing daily metric summaries,
   source identity, deduplication, deletion suppression, and reporting semantics.
4. **Playback UI and map:** Integrate controls, cumulative stats, timeline, and cursor-driven
   route reveal into Daily overview.
5. **Privacy and device review:** Verify mask/lock clearing, source deletion, history-sharing
   opt-ins, online-map gating, and device labels.
6. **Acceptance:** Verify dates, daylight-saving boundaries, route sessions and gaps, stat
   accumulation, overlap, pagination, accessibility, and offline use with deterministic data.

Sleep remains deferred for this proposal. If it is reconsidered later, treat sleep as a
separate sensitive source with explicit read consent, source attribution, local retention and
deletion, and independently reviewed transfer behavior. Music playback is another possible
future provider; it would need an explicit source and permission, timestamped playback
intervals, and a clear policy for track names and history retention. Do not collect sleep or
music as part of the initial replay work, and do not make either a prerequisite for the core
playback and provider interface.

## Acceptance criteria

- Selecting a day shows only records whose event times or intervals overlap that local day.
- Crossing-midnight intervals are clipped correctly, including daylight-saving transitions.
- Play, pause, restart, speed, and scrub controls move one cursor through the selected local
  day; changing dates resets playback to the beginning of that day.
- App/site counters increase from recorded interval time as the cursor advances, with browser
  app and website counters kept separate.
- Step totals accumulate from timestamped step buckets only. Day-only sources remain clearly
  labeled as daily totals, and no counts are interpolated into unsupported times.
- When travel history exists for the selected date, the map reveals only route samples reached
  by the cursor and preserves recording sessions, gaps, timestamps, and accuracy.
- The default route map renders stored coordinates without network access; the online basemap
  remains explicit and follows existing network-pause and renderer shutdown rules.
- PC app intervals, website intervals, phone daily totals, task entries, and travel samples
  keep their distinct timing precision and source identity.
- Website time is not added to browser app time; task duration and scheduled calendar time
  remain separate from observed computer use.
- Location gaps and accuracy remain visible through the existing Travel history detail.
- The page distinguishes no records from untracked, paused, incomplete, unavailable, and
  unshared data where the source can report those states.
- Opening or refreshing Day Replay does not change collection, permissions, sharing, or
  network behavior.
- Masking and lock remove visible private details; source deletion removes the corresponding
  projected facts.
- Day Replay works offline for locally available data and introduces no AI requirement.
- New time-based statistics can be added through the stat-provider interface without changing
  the replay cursor or core event model. Each new provider must declare its temporal
  resolution, source, permission, coverage, aggregation, and privacy behavior.
- Keyboard and screen-reader users can identify timeline times, source/device labels,
  coverage states, playback state, cumulative values, and navigation actions.

## Delivered behavior and bounds

`logging/replay.py` supplies the local projection and `StatProvider` protocol;
`ui/desktop/day_replay.py` supplies native playback in Daily overview. The existing
Summary route, Activity, usage charts and reflection draft lifecycle are preserved.
One UTC cursor spans the actual 23-, 24- or 25-hour local day. Playback uses elapsed
monotonic time at 60×, 300×, 900× or 3600×. Arrow keys scrub by a minute; Page Up/Down
scrub by an hour. Changing the date or timezone resets playback; hiding the page pauses
playback and shuts down its online renderer.

Details initially include 200 chronological facts and can expand to 10,000. Cursor usage
aggregates query all matching intervals independently of this detail limit. Route replay
reads up to 20,000 samples per source and explicitly reports an incomplete route beyond
that bound. Source detail remains the route to further records. Recorded routes are split
by source, session, midnight, sampling gaps and unreliable fixes using the existing route
rules. The marker and map viewport use revealed coordinates only.

Metrics v2 adds optional ordered, disjoint `step_buckets` to an authoritative daily step
report. Buckets have aware `start`, `end` and integer `count`; they inherit the owning
source/day identity and revision. Replacing a day revision replaces its bucket set
atomically. Bucket counts may cover less than the daily total, never more. Summaries
continue using the daily `value` once. Retention, source deletion and suppression operate
on the owning day, including its buckets. No database migration or second replay store
is introduced. JSON, pinned LAN, encrypted snapshots, cloud relay and opted-in peer history
retain their existing size, approval, revision and deletion boundaries. Snapshot exports
are split by bytes as well as row count.

Phone per-app details are bounded at 10,000 records per reporting date. Coverage includes
complete source/timezone daily phone totals independently of that bound and labels any
truncation. Source coverage can expand for the full permission and precision descriptions.
Additional local providers register a source label and factory with the controller; replay
discovers their filters and counters without changing the cursor or core fact model.

Companion 0.8.1 (versionCode 13) supplies completed 15-minute Health Connect aggregation
buckets under the existing step-read consent. Phone sensor totals remain daily-only.
Android app use remains daily-only. Install the updated desktop before transferring v2
step reports. Earlier daily-only v1 senders remain supported. Sleep/music are not collected.

Regression coverage is in `tests/test_day_replay.py`, `tests/ui/test_day_replay_ui.py`,
and the metrics-receiver, cloud-relay and device-sync suites. Evidence and exact commands
are recorded in `PERSONAL_HUB_IMPLEMENTATION_STATUS.md`. Physical Health Connect recording,
permission revocation on a real phone, and a manual screen-reader review still require
device/user acceptance; deterministic tests do not claim those results.

## Related specifications

- [Tracking and Logging](PERSONAL_HUB_LOGGING_IMPLEMENTATION.md)
- [Weekly review](PERSONAL_HUB_WEEKLY_REVIEW.md)
- [Personal metrics](PERSONAL_HUB_METRICS.md)
- [Location history](PERSONAL_HUB_LOCATION_HISTORY.md)
- [Windows screen time](PERSONAL_HUB_SCREEN_TIME.md)
- [Android screen time](PERSONAL_HUB_ANDROID_SCREEN_TIME.md)
- [Privacy and data boundary](PERSONAL_HUB_PRIVACY.md)
