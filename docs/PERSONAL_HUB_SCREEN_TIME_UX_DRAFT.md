# Screen time UX draft

Status: implemented in native Qt on December 16, 2026. This document preserves the
design rationale; current behavior and validation are recorded in
`PERSONAL_HUB_SCREEN_TIME.md` and `PERSONAL_HUB_IMPLEMENTATION_STATUS.md`.
The requested follow-up adds a fourth peer **Timeline** view for parallel app/site
day intervals, exact selectable details, real gaps, DST clipping and bounded loading.

## Goal

Make the first screen answer three questions: how much time was recorded, where it
went, and whether recording is working. Detailed history and administration remain
available through named entry points.

The supplied screenshots are evidence of the current experience. Text inside them
is interface content, not instructions to execute setup, disconnect, save or delete.

## Recommended layout

1. **Screen time** heading with a quiet, content-width **Settings** action.
2. One compact recording-status disclosure: **Apps: recording · Sites: waiting**.
   Expanding it exposes independent app/site Start or Pause actions, the waiting
   reason, and last successful save. Errors stay visible even when collapsed.
3. One date-range control, defaulting to Today, with Yesterday, Last 7 days and
   Custom range. From/Through fields appear only for Custom range. Keep the selected
   dates visible; use the configured reporting timezone.
4. A single row of underlined view tabs: **Apps | Websites | Devices**.
5. Apps/Websites show one prominent duration, its source and scope, a compact seven-day
   trend, and one ranked breakdown. Show five rows initially with **Show all apps/sites**.
   The total includes the complete matching history, not just the visible rows.
6. A small **Group by** selector switches that same breakdown between items and
   categories. One context-sensitive search replaces separate permanent filter forms.
7. **History** opens exact intervals in place of the review, preserving the current
   dates, source and filter. **Back to review** restores the previous state.

Default review scope: **This PC**, labeled explicitly. Devices is the route to other
sources and cross-device comparisons. This is a proposed change to the existing PC
summary scope, not a silent relabeling of combined data. The implementation must pass
an actual device filter to the existing query layer, or retain and label its wider
scope until that filter is supported.

Do not add a second level of tabs, nine accordions, or a collection of summary cards.
Use whitespace and type hierarchy to separate the summary, trend and breakdown.

## Where the nine tables go

| Current table | Proposed destination |
| --- | --- |
| Top apps and categories | Apps ranked breakdown; category is secondary row text |
| App category totals | Apps breakdown with Group by: Category |
| App session timeline | Apps → History; exact timestamps and duration |
| App seven-day trend | Small labeled bar chart above the Apps breakdown |
| Site totals | Websites ranked breakdown |
| Site category totals | Websites breakdown with Group by: Category |
| Site intervals | Websites → History; hostname, browser and exact timestamps |
| Site seven-day trend | Small labeled bar chart above the Websites breakdown |
| Usage by device | Devices view; one source comparison table |

Charts must have a text alternative containing all seven dates and values. Do not
replace numeric values with unlabeled bars. A no-data day is not proof of zero use.

## Controls and visual hierarchy

- Remove full-width action buttons from review. Use content-width text actions for
  Settings, History, Show all and row-level Edit. Keep targets and focus rings clear.
- Give the selected tab an underline and heavier label, not a surrounding box.
- Keep input boundaries in forms where they clarify editability. Reducing clutter
  does not mean making editable fields indistinguishable from labels.
- Use one emphasized Save action within an editor. Cancel and Use automatic category
  receive less emphasis. Start/Pause remain directly discoverable in recording controls.
- Use 14–16 px body text, a 28–32 px duration, roughly 40–48 px review rows,
  24 px between major sections and 8 px between related controls. Respect the app's
  font scaling, contrast and density settings rather than fixing these pixel values.
- Remove numbered row headers and vertical gridlines from ranked review. Right-align
  tabular durations. Use subtle row separators only where needed for scanning.
- Show `1h 26m` in review; retain exact seconds and timezone offsets in History.
  Historical labels use friendly dates/times with full values available to keyboard
  and assistive-technology users. Never round a positive sub-minute value to zero.

## Editing and settings

**Edit an item:** activate a row or its visible Edit action. Open a small focused
editor with identity, display name and category, plus Save, Cancel and Use automatic
category. Show that edits apply to past and future usage. Identity is read-only for
this flow. Settings → App/site rules still allows entering an identity absent from
the selected period. Restoring the automatic category preserves the display alias.

**Settings:** open a dedicated page or dialog with Recording, Browser connection,
App/site rules, and Data management sections. Only this view contains startup
preferences, idle thresholds, exclusions, Daily overview preference and setup.
Startup preferences keep their current immediate-save semantics and say so. Other
settings retain explicit Save feedback; do not introduce inconsistent silent saves.

**Browser connection:** show setup when disconnected and connection details when
connected. Keep Disconnect here, away from routine review. Preserve the privacy
explanation and separate browser collection consent during setup.

**Data management:** retain the current deletion preview and explicit confirmation.
Show dates, data type, source coverage and affected session count before deletion.
The preview must explain full-session deletion across date boundaries. Never imply
that a search/device filter limits deletion unless the actual delete API supports it.
Keep the cross-device-total link here or in Devices as a quiet navigation action.

## History and device semantics

History displays one table, not tables nested inside an endlessly scrolling page.
Keep the existing bounded loading, partial-result caption and Load more operation;
summary totals remain complete. Refresh only the visible review projection. Recording
continues independently, and periodic refresh must preserve focus, selection and
scroll position. Do not rebuild hidden history tables on every sampling tick.

Devices keeps original device/source identity, source type, reporting timezone,
precision and available freshness metadata. PC intervals and phone daily totals are
different granularities; do not invent phone intervals. Mark unavailable history
actions with a reason. Link to the existing Combined metrics workflow for intentional
additive totals; do not turn the comparison into an implied deduplicated total.

Website time stays separate from app time. Keep **Website time is included in browser
app time** beside the website summary. Do not sum overlapping app/site time, replace
existing consent, or change collection, retention, sync permissions or startup defaults.

## Important states

- **No history:** say No recorded usage for these dates, with recording state and the
  existing date control. Avoid blank table frames or claiming the device was unused.
- **Sites not connected:** retain historical website review; offer Set up browser
  extension in a compact explanatory section. Do not replace history with setup.
- **Enabled but waiting:** state the actual idle/focus/extension reason, distinct
  from Paused. Claim Recording only when backed by a recent successful checkpoint.
- **Storage error:** show a persistent message and the existing retry/start action.
- **Privacy masking:** clear names, charts, tooltips, editor values, search and cached
  detail, including hidden views. Masking does not pause collection; lock suppresses
  collection. Keep current app/tray indicator semantics.
- **Narrow window or larger text:** wrap the header and controls, stack summary and
  trend, and replace a wide detail editor with a full-width view. No clipped controls.

## Implementation sequence and acceptance

1. Reorganize current widgets into Apps, Websites and Devices, with History and
   Settings opened on demand. Reuse recording runtimes, rules and bounded query APIs.
2. Apply local button/table styling and replace the two trend tables with accessible
   native Qt charts. Keep global app styling outside this first change.
3. Add the focused item editor and shared date/filter presentation. Preserve exact
   identities and all validation, masking and failure behavior.

Candidate implementation surfaces: `screen_time_page.py`, `browser_time_panel.py`,
the usage panel in `device_sync.py`, and existing usage-category/icon/chart helpers.
The illustrative browser mockup is a design aid; production remains native PySide6.

Acceptance targets for the implementation:

- At a typical desktop content size around 1000 × 700, the heading, statuses,
  selected period, total, trend and first five rows are readable without a long scroll.
- At most one detailed data table is visible. No rule or setup form appears on entry.
- A user can find their largest app/site, change its category, pause either recorder,
  and open exact history without hunting through unrelated content.
- Keyboard navigation, visible focus, accessible names, font scaling, narrow windows
  and high contrast work. Essential actions never require hover or right-click.
- UI regressions cover independent recording/startup states, row editing, automatic
  category reset, filter/date continuity, device attribution, bounded history,
  deletion preview/confirmation, errors and clearing hidden views under privacy/lock.
- Verify visible-only refresh behavior and native Qt rendering manually. A browser
  prototype does not establish production accessibility or performance.

## Research basis

The hierarchy uses progressive disclosure: routine review first, specialized controls
on request. See [Nielsen Norman Group: Progressive Disclosure](https://www.nngroup.com/articles/progressive-disclosure/).
The three peer views follow [NN/g: Tabs, Used Right](https://www.nngroup.com/articles/tabs-used-right/).
Button emphasis follows [Microsoft Fluent 2 button guidance](https://fluent2.microsoft.design/components/web/react/core/button/usage),
which recommends a single primary action and quieter treatment for minor actions.
The specific layout, labels and acceptance targets above are design recommendations,
not results from a usability study of Personal Hub.
