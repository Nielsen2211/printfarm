# Design system

Everything lives in `app/static/style.css` (tokens and components), `app/static/grafit.css` (the Grafit look, loaded last) and `app/static/ui.js` (JS helpers). New pages should only need these classes; avoid new colours or one-off styles. Put page-specific CSS at the bottom of `style.css` under a `/* ---- <feature> ---- */` heading, or in `app/static/<feature>.css` linked from `index.html`.

## Checks before a page is done

- Look at it at 1440, 1100 and 390 px wide, in dark and light mode, in English and Danish (Danish words are longer).
- Nothing may stick out to the right on a phone: flex and grid children that hold text need `min-width: 0`; use
  `minmax(0, 1fr)` instead of `1fr` in grids.
- Keep one even gap between sections (1.2rem on the overview). Never let two cards touch.
- A `.section-head` is a title bar: put a `.panel`, `.card`, `.pcards`, `.tiles`, `.cam-strip` or `.pgroups` right after it
  (those get a body), or make it the first child of a `.card`/`.panel` (it then fills the top edge). Don't wrap the content
  in an extra plain `div`, and don't give the head an inline margin or padding: both break the spacing.
- Units go through `t()` too (`t("h")` is "t" in Danish), never a hard-coded Danish letter.

## Look: Grafit

Since 2026-12-08 the app uses the **Grafit** theme, picked by Rasmus so Spoolmill feels in the family of slicers and farm
managers: neutral graphite, a dark sidebar in both modes, compact panels, section heads as title bars on the panel under them,
printer cards with a title bar (name + status), thin square progress bars, radii 4-8 px, only faint shadows, and one cyan signal colour
(`--accent`). Colours are tokens in `style.css`; component tuning is in `grafit.css`, and `polish.css` (premium details, see below) loads last.
Base size: `:root` font-size is 15 px (raised from 14 px on 2026-12-10 because Rasmus found the UI a bit small). Size things in
rem so they follow it.
Don't bring back gradients, glows or big rounded cards. Pick a colour only from the tokens. Earlier proposals (not chosen) and
the preview scripts are in the project files folder `designtemaer/`.

### Polish (2026-12-10) and what not to do

Rasmus kept Grafit and asked for "nice details, still minimal". A first version with glows, coloured stripes and loops
was "too AI", so `polish.css` now keeps only details that carry information:

- Surfaces stay flat. Only things that float (toasts, dialogs, the printer window) get a shadow (`--float`).
- A printing printer card has a plain accent border; nothing else marks status beyond the badge and icon.
- Numbers use tabular figures; progress rings and bars ease to a new value.
- A `.empty` that holds only a `.spinner` is drawn as quiet skeleton lines (CSS `:has()`), so keep using
  `<div class="empty"><span class="spinner"></span></div>` as the placeholder. `.skel` is one skeleton line.
- Toasts are a plain panel bottom right; the icon carries the colour. Buttons press down 1 px; focus is a 2 px outline.
- `motion.js` (`pageEnter`, called by the router) fades a new page in for 0.16 s. Live redraws don't call it.
- All motion is inside `prefers-reduced-motion: no-preference`.

Avoid the common AI-design tells (sources: The Fountain Institute "7 tells", Impeccable "anti-patterns", Noqta "AI design slop"):
glows and neon accents on dark, gradients (text, buttons, borders), a coloured stripe on one side or the top of cards and rows,
the same soft shadow on every card, cards inside cards, big icons in rounded boxes as decoration, status dots everywhere,
glass blur, count-up "hero" numbers, looping shimmer or breathing animations, bouncy easing, many scattered animations,
"Live"/"New" badges, and every button primary.

## Tone

- Friendly, plain English (main language) and Danish (second language, see ARCHITECTURE.md "Language"). Talk to the user ("Clear the plate", "Waiting for you"), not about the system.
- Say what to do next. Every empty state has a button; every error says how to fix it.
- Hobby users see a simple app. Farm features show up only when their module is on (`module:` on the page) or the profile is `business`/`farm` (`profile()` in `store.js`).

## Tokens (CSS variables)

| Token | Use |
|---|---|
| `--bg`, `--bg-2`, `--panel` | page background, subtle fill, cards |
| `--bar-bg` | title bars of panels, cards and table heads |
| `--side-bg`, `--side-line`, `--side-ink`, `--side-ink-2`, `--side-hover` | the dark sidebar (and phone top bar and menu) |
| `--ink`, `--ink-2`, `--ink-3` | text: main, secondary, faint |
| `--line`, `--line-2` | borders |
| `--accent`, `--accent-2`, `--accent-soft`, `--hero` | signal cyan, hover, soft fill, solid fill behind logo-style icons |
| `--printing`, `--done`, `--ready`, `--paused`, `--failed`, `--offline` (+ `-bg`) | status colours |
| `--r-sm`, `--r`, `--r-lg`, `--r-btn` | radii 4 / 6 / 8 px, buttons 4 px |
| `--shadow-sm`, `--shadow`, `--shadow-lg` | elevation |

Dark mode follows the device unless the user picks light or dark (sun/moon button in the menu bar, or Settings →
Appearance; saved per browser). `static/theme-boot.js` runs in `<head>` and sets `<html data-theme="light|dark">`; the CSS only
looks at that attribute. Only use the tokens and it works. A dark-only rule is written `[data-theme="dark"] .x { … }`
(or `:root[data-theme="dark"]` for tokens), never `@media (prefers-color-scheme: dark)`, or the button can't switch it.
Code that needs to know the mode reads `document.documentElement.dataset.theme` and listens for the `themechange` event.

**Status colours:** put `st-<status>` on an element and use `var(--sc)` / `var(--sbg)` inside it. Statuses: `printing`, `preparing`, `clear_plate`, `finished`, `success`, `ready`, `idle`, `paused`, `failed`, `error`, `cancelled`, `offline`.

## Components

| Class | What |
|---|---|
| `.page-head` | page title + subtitle + buttons. Use `pageHead(title, sub, actionsHtml)` |
| `.section-head` | section title row with `.meta` and `.spacer` |
| `.card`, `.card.pad-lg`, `.card.hover`, `.panel` | surfaces (`.panel` has no padding, for tables/lists) |
| `.btn` + `.primary` `.success` `.danger` `.danger-ghost` `.ghost` · `.sm` `.lg` `.icon-only` | buttons; `.btn-row` (`.end`, `.center`) to lay them out |
| `.badge.st-x` | status pill with icon |
| `.tag` | small grey label |
| `.chip[aria-pressed]` | filter chips |
| `.segmented > button[aria-pressed]` | view switcher |
| `.choices > .choice[aria-pressed]` | big selectable cards with `.choice-icon`, `strong`, `p`, `.check`; `.choices.choices-2` for at most two per row (4 options make 2 × 2) |
| `.toggle-list > label.toggle-row` | settings rows with `.ti` icon, text and `.switch` |
| `.switch > input[type=checkbox] + span` | on/off switch |
| `.form`, `.field` (`label`, `input`, `.hint`), `.two` | forms |
| `.counter` | − number + stepper |
| `.todo > .todo-item.st-x` | action list (`.ti`, `.txt strong/span`, button) |
| `.stats > .stat.st-x` | KPI tiles (`.si` icon, `.v` value, `.l` label) |
| `table` in `.panel .table-wrap`, `tr.link` | tables; put `.hide-sm` on the `th`/`td` of columns that can go on a phone |
| `.kv` (`dt`/`dd`) | key/value list |
| `.bar > i[style=width:%]`, `ring(value, size)` | progress |
| `.alert` (`.info` `.warn` `.ok`) | inline messages |
| `.empty` via `emptyState({art, title, text, actions})` | empty states, always with an action |
| `.spinner` | loading |
| `.drop` | file drop zone |
| `.pcards > .pcard`, `.tiles > .tile` | printer card / compact tile (use `printerCard(p)` / `printerTile(p)`) |

## JS helpers (`ui.js`)

`$`, `$$`, `esc` (always escape user text), `api(path, {method, body})`, `act(fn, okMsg)`, `toast(msg, "ok"|"err")`, `confirmModal(title, text, okLabel, danger)` (never `window.confirm`), `icon(name, "lg")`, `ring(value, size)`, `pageHead()`, `emptyState()`, `fmtDur()`, `fmtClock()`, `fmtWhen(secondsFromNow)`, `fmtTemp()`, `deferWhileTouching(fn)` for live redraws.

Icons: `home printer history plus check pause play stop upload alert offline thermo settings search x chevron back sparkles spool layers pin edit trash clock wifi grid rows info hand box download refresh archive shield camera expand rotate folder tag filter sort`. Add new 24×24 stroke icons to the `P` map in `ui.js`, in the same style: our own set (Rasmus picked it 2026-12-10, proposal in project files `ikoner/`), stroke 1.75 with round caps and joins, rounded corners, and a soft tint inside the main shape. Draw the tinted shape first with `class="d"` (filled with the text colour at 28 %, no stroke), then the same outline; small solid dots use `class="f"`.

Printer helpers (`printer-ui.js`): `statusBadge(p)`, `printerCard(p)`, `printerTile(p)`, `openPrinter(id)`, `bindPrinterActions(el)`, `addPrinterFlow(el, {onAdded})`.
