# Personal Hub motion plan

Written January 1, 2027. Covers the Windows app and the Android companion.

## Rules

1. **Motion explains a change.** It shows where something came from, what changed, or which
   direction time moved. Unrelated data gets a short fade, not a morph
   ([Object Constancy](https://bost.ocks.org/mike/constancy)).
2. **Input never waits.** The app's state changes first; motion plays over the finished result
   and lets clicks and keys through. A new action replaces a running animation.
3. **No work per frame beyond painting.** A frame may not query the database, rebuild a table,
   change a layout or restyle a widget.
4. **Nothing moves on its own.** Every animation ends in under half a second, except playback
   that the user started and can pause
   ([WCAG 2.2.2](https://www.w3.org/WAI/WCAG22/Understanding/pause-stop-hide)).
5. **Off means off.** The app's animation setting and the Windows or Android system setting each
   turn motion off. Everything then shows its final state at once.
6. **Privacy wins.** Masking and locking end every animation and drop its pictures immediately.
7. **Records stay honest.** Motion never invents a position, a time or a value. Text and
   accessibility descriptions always hold the exact final value, also during an animation.

## Timing

Curves come from [Material motion](https://github.com/material-components/material-components-android/blob/master/docs/theming/Motion.md).
Durations are at the short end of its scale, because this is a desktop tool used all day.

| Token | Duration | Curve | Used for |
| --- | --- | --- | --- |
| Quick | 120 ms | standard | hover, playhead bubble |
| Enter | 180 ms | emphasized decelerate | pages, sections, periods |
| Move | 220 ms | standard | indicators, list rows, playhead seek |
| Draw | 380 ms | emphasized decelerate | charts, timeline sweep |

## Building blocks (`ui/desktop/motion.py`, `motion_widgets.py`)

- **Policy**: one switch for "is motion allowed", plus "finish everything now".
- **Tween**: drives a painted widget from its old picture to its new one. It finishes at once if
  the widget is hidden, scrolled out of view or motion is off. It waits while a page is entering,
  so a chart starts to grow after its page has arrived.
- **Surface transition**: one picture of the finished page fades and slides in. It replaces the
  old opacity effect, which redrew the live page through an off-screen buffer.
- **List motion**: rows glide from their old to their new place (the
  [FLIP technique](https://motion.dev/examples/js-notifications-list)), using two pictures of the
  list rather than moving widgets.
- **Sliding indicator**: a short accent bar that moves to the selected item.

## Features

| Feature | Reference | What it becomes |
| --- | --- | --- |
| Navigation | [Material fade through](https://github.com/material-components/material-components-android/blob/master/docs/theming/Motion.md), [Smooth Tabs](https://motion.dev/tutorials/react-smooth-tabs) | Page fades up; accent bar slides to the selected page |
| Tabs, Settings sections | [Smooth Tabs](https://motion.dev/examples/react-smooth-tabs) | Underline slides; content enters from the side of the chosen tab |
| Home totals | [NumberFlow](https://number-flow.barvian.me/) | Only changed digits roll |
| Home cards | [Reorder grid](https://motion.dev/examples/react-reorder-grid) | Existing glide kept, on the shared curve and off with the shared switch |
| Tasks | [To-do list](https://motion.dev/tutorials/react-todo-list), [Strike-off list](https://codemyui.com/strike-off-todo-list-animation/) | A line strikes a completed task, it fades, the rest close the gap |
| Focus timer | [CSS-Tricks countdown ring](https://css-tricks.com/how-to-create-an-animated-countdown-timer-with-html-css-and-javascript/) | A ring around the clock moves smoothly between seconds |
| Calendar | [Directional calendar transitions](https://helpcentral.componentone.com/nethelp/c1calendar/animation.htm), [GNOME Calendar proposal](https://gitlab.gnome.org/GNOME/gnome-calendar/-/issues/1041) | Earlier enters from the left, later from the right; view changes fade |
| Alerts, messages, news, watches | [Notification list](https://motion.dev/examples/js-notifications-list) | New rows fade in, removed rows fade out, others glide |
| Attention banner | [Toast stack](https://motion.dev/examples/react-toast-stack) | Drops in once; never moves the page below step by step |
| Screen time, unlocks, usage charts | [Bar and arc updates](https://observablehq.com/notebook-kit/ex/d3/pie-chart-update), [Object Constancy](https://bost.ocks.org/mike/constancy) | Bars grow and morph; slices follow the same app between periods |
| Metrics trend | [Animate a line](https://maplibre.org/maplibre-gl-js/docs/examples/animate-a-line/) | Line draws from left to right |
| Travel, places | [Animate a line](https://maplibre.org/maplibre-gl-js/docs/examples/animate-a-line/), [Animated route](https://docs.maptiler.com/sdk-js/examples/animated-route/) | Route draws in; the map glides to a chosen place |
| Appearance | [Material fade](https://github.com/material-components/material-components-android/blob/master/docs/theming/Motion.md) | The old theme cross-fades into the new one |
| Listening history | [Equalizer bars](https://codepen.io/geoffgraham/pen/XmMJqj/) | Rejected: endless motion for a history page breaks rule 4. It gets the page motion only |
| Loading | [Loading guidance](https://builder.aws.com/content/3M2CqltW6KlyigfOOolCKaohj0D/stop-treating-a-spinner-as-a-default-design-loading-feedback-by-how-long-the-wait-is) | No spinners or skeletons added: local pages appear in under 50 ms |

## Day Replay

References: [route and data scrubbing](https://dev.to/mapbox/mapbox-demo-bike-route-visualization-color-gradient-and-data-scrubbing-ux-9kb),
[animated route](https://docs.maptiler.com/sdk-js/examples/animated-route/),
[pulsing dot](https://maplibre.org/maplibre-gl-js/docs/examples/add-an-animated-icon-to-the-map/).

Playback updated everything four times a second, so the playhead moved in visible steps. One
update cost about 20 ms with a route, too much to simply repeat it more often.

- **Two rates.** The playhead, played area and route marker move on every display frame. Tables,
  counters and records keep their four updates a second.
- **Cached lanes.** The day's bars are drawn once and reused until the data or size changes.
- **Playhead.** It carries a time bubble. A click makes it glide to the new time while the exact
  time changes at once. Dragging follows the pointer with no easing.
- **Played and coming.** Hours ahead of the cursor are dimmed and the current records are
  outlined. Everything returns to full color when the replay is reset. High contrast never dims.
- **Exact when it stops.** Pausing, releasing a drag and reaching the end always refresh the
  numbers at the exact cursor. Without motion the replay steps with its data.
- **New day.** Lanes sweep in once from the start of the day.
- **Hover.** A thin guide shows the time under the pointer before a click.
- **Day stats.** A soft bar behind each row shows how much of the day's total has been reached.
- **Route.** The day's full path is drawn faintly and the traveled part over it. The marker glides
  between fixes joined by a line, and jumps across a recording gap.
- **Online map.** It frames the whole day once and no longer re-centers on every update, so it
  stays where the user moved it.
- **GIF export.** Hours ahead are dimmed in the exported timeline too.

## Android companion

`CompanionMotion.kt` holds the timings and a few small helpers. Motion follows the phone's "Remove
animations" setting and is read only while drawing.

- A chosen destination arrives from the side of its button.
- The day's step total counts up; its accessible text is always the exact total.
- The app timeline draws in and the hourly bars grow once per day shown.
- "Show / Hide" sections open and close instead of jumping.
- Rows of a newly downloaded desktop page, and newly queued entries, fade in.

## Measured results

Median of a synthetic busy day (800 sessions, 1,600 location fixes), drawn off-screen on the
development PC, January 1, 2027. These are not measurements of the running app on a display.

| Measure | Before | Limit | After |
| --- | --- | --- | --- |
| Playback frame without a data update, including painting | 19.8 ms | 8 ms | 0.6 ms |
| Playback data update, including painting | 19.8 ms | 20 ms | 10.6 ms |
| Playhead updates a second | 4 | – | about 60 (187 in 3 s; longest gap 27 ms) |
| Painting the day timeline | 5.6 ms | – | 0.3 ms |
| Painting the route overview | 6.0 ms | – | 0.4 ms |

Switching pages, both versions measured alternately on a smaller day (200 sessions, 400 fixes, two
runs each): Home 8–10 ms before and 8–9 ms after, Calendar 36 and 36, Tasks 8 and 6–7, Inbox 7–8
and 7, Screen time 25–26 and 29, Settings 6–7 and 6–8, Summary 62–70 and 64–65. All stay within the
limit of 10 ms slower.

Android was checked for correctness on an emulator only. Its software drawing says nothing about
frame rates on a phone, so none are claimed.
