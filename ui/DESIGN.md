# Satchel UI design standard

How the curator UI looks, behaves, and speaks. Read [`PRODUCT.md`](PRODUCT.md) first: it defines who the UI is for and what earns space on a page. This document specifies the **Archival Workbench** system used across every screen.

The code is the source of truth: tokens in `src/index.css` and `tailwind.config.ts`, shell in `src/components/Shell.tsx`, and shared primitives in `src/components/ui.tsx` and `src/components/DiffView.tsx`. If this file and the code disagree, update whichever is wrong in the same change.

## Principles

The aesthetic is **Archival Workbench**: crisp ink on white paper paired with a warm-stone tonal sidebar rail, hairline dividers, and one cobalt accent. People scan lists, tables, and diffs here to decide what to ship, so:

1. **Summary first, action in ink.** One primary ink button per screen (`btn-primary`). Everything else is quieter.
2. **Hairlines and space over nested boxes.** Use hairline dividers (`border-line`) and generous whitespace for hierarchy. Never nest cards inside cards, and never place 2px colored left stripes on rows or panels.
3. **One selection language.** Active items on a tonal track (`Shell` sidebar, `Segmented`, `ListRow`, Inbox queue) elevate as a crisp `bg-surface` surface with `shadow-xs ring-1 ring-line`. Dropdown menus mark the active option with a trailing accent checkmark (`ICONS.check`).
4. **Uniform controls.** Every toolbar button, `SearchInput`, `Segmented`, `Dropdown`, and `FilterSelect` shares the same height (`h-9` on phones, `sm:h-8` on desktop) and border radius (`rounded-md`). Toolbar filters always use `Dropdown` / `FilterSelect`, never raw OS `<select>`.
5. **Colour means state, never decoration.** Dots (`good`, `warn`, `bad`, `accent`, `info`) and soft tints appear only when an item differs from normal or needs human review.
6. **Plain words, sentence case.** Geist sans carries all UI chrome, headings, table headers, badges, and buttons. Geist Mono is reserved strictly for technical artifacts (item keys, versions, SQL, diffs, diffstats, keyboard caps, and tabular counts). Zero ALL-CAPS kickers above headings.

## Foundations

### Colour

Tokens are RGB triplets in `src/index.css` (allowing Tailwind alpha modifiers such as `bg-accent/40`), switched via `data-theme` on `<html>` through `src/lib/theme.ts`.

| Token | Light | Dark | Use |
| --- | --- | --- | --- |
| `bg` | `#FFFFFF` | `#111215` | main work canvas, page ground |
| `rail` | `#F6F6F4` | `#0C0D10` | sidebar rail, triage queue ground, subtle control tracks |
| `surface` | `#FFFFFF` | `#17181C` | cards, inputs, menus, dialogs, elevated selected rows |
| `sunken` | `#F5F5F2` | `#1D1F24` | hover tint, table header tint, recessed segmented tracks, code |
| `line` | `#E7E7E3` | `#282A31` | all borders and hairline dividers |
| `ink` | `#141518` | `#F0F0EE` | primary body text |
| `muted` | `#64676E` | `#9AA0A6` | secondary text, labels, metadata |
| `primary` / `primary-ink` | `#141518` / `#FFFFFF` | `#F0F0EE` / `#111215` | the one primary ink button per screen |
| `accent` / `accent-soft` | `#2B4AE0` / `#EEF1FD` | `#8698FF` / `#1E2342` | links, focus ring, active icons, checkmarks, endorsed flags |
| `good` / `good-soft` | `#157347` / `#E8F6EE` | `#6AC48A` / `#183424` | live, passed, published, diff additions |
| `warn` / `warn-soft` | `#9A580A` / `#FDF3DD` | `#E4B054` / `#3A2C13` | needs human review: open inbox, unpublished drafts |
| `bad` / `bad-soft` | `#C02B23` / `#FDECEA` | `#F08070` / `#3F1D19` | failed, error, destructive action, diff deletions |
| `info` / `info-soft` | `#4152D0` / `#EDEFFD` | `#93A0F5` / `#202444` | agent-originated proposals and neutral activity |

- **Ink is for the primary action; accent is for navigation and links.** Primary CTAs use `btn-primary`. `accent` marks links, focus rings, active nav icons, and selected menu checkmarks.
- **No decorative glyphs or gradient fills.** Status indicators use simple `6px` dots (`h-1.5 w-1.5 rounded-full`) or `.badge` tags only when a state differs from normal.
- **Contrast:** Body, placeholder, and semantic tone text maintain ≥ 4.5:1 contrast against `bg`, `rail`, `surface`, and `-soft` backgrounds in both themes. Never dim meaningful text below `text-muted` (reserve `/60` only for subtle chevrons or separators).
- **Charts** use `PALETTE` and `TONES` in `src/pages/Observability.tsx`, synced to the light/dark tokens above.

### Typography

**Geist Variable** (`@fontsource-variable/geist`) for UI and prose; **Geist Mono Variable** (`@fontsource-variable/geist-mono`) for identifiers, versions, diffstats, keyboard keycaps, and tabular counts. Both are bundled locally so air-gapped deployments never hit external CDNs.

| Element / Class | Size | Weight / Tracking | Use |
| --- | --- | --- | --- |
| Page title (`PageHeader` `h1`) | `20px` (`text-xl`), `24px` (`sm:text-2xl`) | `font-semibold tracking-[-0.02em]` | once per page |
| Section heading (`SectionHeading` `h2`) | `16px` (`text-base`) | `font-semibold` | section openers |
| Stat / pipeline value | `18px–20px` (`text-lg` / `text-xl`) | `font-semibold tabular-nums tracking-tight` | KPI and loop metrics |
| Body, tables, buttons | `13px` (`text-sm`) | `font-normal` / `font-medium` | standard UI text |
| Prose & mobile inputs | `14px` (`text-base`) | `leading-relaxed` | markdown docs, form inputs on `< sm` |
| Metadata, table headers, badges | `12px` (`text-xs`) | `font-medium` / `font-normal` | column headers, timestamps, help text, `.label-caps` |
| Keycaps & compact mono counts | `11px` (`text-2xs`) | `font-mono tabular-nums` | `.kbd`, queue state counts, sidebar badges |

- **Sentence case everywhere.** Do not add ALL-CAPS eyebrows or kickers above headings.
- **Tabular numbers** (`tabular-nums`) on all counts, percentages, diffstats, and table metrics.

### Space, shape, and depth

- **Full-bleed frame:** Edge-to-edge `h-dvh` workspace (`Shell.tsx`) with `bg-rail` sidebar (`w-56 lg:w-60`) separated by a 1px `border-line` hairline from the `bg-bg` canvas. Below `md`, a 48px top bar opens a modal navigation drawer.
- **Spacing:** Sections sit `space-y-8` (`32px`) apart. Page container pads `px-4 py-6 sm:px-7 md:px-10 md:py-8` (`max-w-[1160px]`). Full-bleed split views (`/inbox`) opt out of container padding so the split pane fills the viewport height.
- **Radius:** `rounded` (`6px` / `5px` inner segments) for small controls and badges; `rounded-md` (`8px`) for buttons, inputs, segmented tracks, and nav rows; `rounded-lg` (`10px`) for dropdown menus, diff blocks, and queue rows; `rounded-xl` (`12px`) for cards, dialogs, and loop strips.
- **Depth:** Hairline borders define structure. `shadow-xs` lifts active selections on tonal tracks (`Shell` nav, `Segmented`, `ListRow`, Inbox queue); `shadow-pop` floats dialogs, sheets, dropdowns, and tooltips. No decorative shadows or blurs (except the subtle backdrop behind sticky headers and the command palette).
- **Icons:** `Icon` with paths from `ICONS` in `src/components/ui.tsx` (24px grid, `strokeWidth={1.7}`, no fills). No emoji or second icon set. Icon-only buttons carry an `aria-label`.

## Navigation and layout patterns

### Sidebar (`Shell.tsx` & `src/components/nav.ts`)

Wordmark, workspace badge (`rounded-md bg-accent`), Search (`⌘K`), Dashboard (or Home for explorers/analysts), and plain sentence-case groups (`Curate`, `Observe`, `Data`, `Setup` for curators/admins; `Explore` for explorers/analysts). Bottom holds an optional `Demo data` exit strip when `?demo=1` is active, Docs ↗ (`docsUrl()`), and the Account menu (theme toggle, sign out). **Inbox** and **Releases** display live tabular counts when > 0.

Keep the sidebar short: additional views of an existing concept live as `Tabs` (`?tab=`) and register in `SUB_PAGES` for `⌘K` discovery.

### Core page archetypes

| Kind | Structure | Examples |
| --- | --- | --- |
| **Action Dashboard** | `PageHeader` with dynamic primary CTA, 3-step Curation Loop strip, hairline-divided `Needs review` + `Unpublished drafts` split, open hairline `Agent activity` metric strip + daily bar chart, inline `Context health` strip | `Dashboard`, `Home` |
| **Full-height Triage Split** | Compact single-row toolbar (`h-9 sm:h-8` uniform controls), `bg-rail/50` left queue with elevated `bg-surface` active cards + `J/K/A/E/D` legend, sticky decision header + inline `DiffView` + inline `Evidence` on the right | `Inbox` |
| **List & Filter Table** | `PageHeader`, single inline filter bar (`SearchInput`, `Segmented`, `FilterSelect` dropdowns), `TableCard` with paging footer | `Library`, `Sessions`, `Evals`, `Sources`, `Connections` |
| **Tree & Detail** | Inline coverage meter, `ListDetail` split (`Catalog`) | `Catalog` |
| **Detail** | `Crumb`, `PageHeader`, `Tabs` or clean sections with sticky secondary rail | `SessionInspector`, `ItemDetail`, `SourceDetail` |
| **Tabbed** | `PageHeader`, `Tabs` (`?tab=`) | `Releases`, `Observability`, `Settings` |

## Component patterns

### Controls, filters, and selection

- **Height lock:** `.btn`, `.input`, `SearchInput`, `Segmented`, `Dropdown`, and `FilterSelect` are `h-9` (`36px`) on phones and `sm:h-8` (`32px`) on `sm+`. Inline table/row compact buttons use `.btn-sm` (`h-9 sm:h-7`).
- **Selection:**
  - `Segmented` (`bg-sunken/80 p-0.5`): active tab is `bg-surface text-ink shadow-xs ring-1 ring-line/80`.
  - `Dropdown` & `FilterSelect`: menu items highlight on hover/focus (`bg-sunken`) and mark the selected item with `font-medium` + trailing `<Icon d={ICONS.check} size={13} className="text-accent" />`.
  - `ListRow` / Inbox queue: inside a `bg-rail/50` list container, active row uses `bg-surface text-ink shadow-xs ring-1 ring-line`.
  - Checkbox tables (`Changes`, `Evals`): checked rows tint softly with `bg-accent-soft/45` without left-edge stripes.

### Diffs and diffstats (`DiffView.tsx`, `UnifiedDiff.tsx`)

- **Inline `DiffView`:** Renders parsed unified diff hunks with dual line numbers (`old` | `new`), `+`/`-` gutters, soft semantic tints (`bg-good-soft/65` / `bg-bad-soft/65`), diffstat (`+N` / `-N`, omitting zero counts), and a compact `Diff | Preview` toggle (`h-7`). Pass `compactHeader` inside multi-change cards where the parent header already displays the file key and type.
- **Monaco** (`CodeEditor` / `CodeDiff`) is reserved for full editing sheets (`ItemEditor`) and explicit side-by-side comparison views, keeping triage instantaneous.

### States and flags

- **State (`StatusDot`, `StatusLine`):** `6px` colored dot + sentence-case label (`published`, `draft`, `answered`, `Live`). Do not repeat the default state on every row when most items share it.
- **Flag (`.badge`):** Rare metadata markers (`git`, `endorsed`, item type, signal kind).
- **Empty / Loading / Error:** `EmptyState` explains what is missing and the next UI or CLI step; `Loading` or shape-matched skeletons (`Skel`) prevent layout flash; `ErrorBox` renders inline `role="alert"` failures. Absent values render `–`.

### Forms and overlays

- **Forms:** `.label` above the control, at most one line of `text-xs text-muted` help below stating constraints or consequences. Secrets use password inputs with `"Encrypted at rest and never shown again"` or `"Stored. Leave empty to keep it."`.
- **Overlays:**
  - `Modal` (`max-w-md`, bottom sheet on `< sm`): confirmations only (reject, dismiss, delete, rollback).
  - `Sheet` (`512px`, or `wide` `768px` for editors/guides; URL-synced via `useSheetParam()`): create, edit, and step-by-step setup flows; asks `"Discard your changes?"` when `dirty`.
  - Footer order: secondary test action far left, `Cancel`, then one `btn-primary` result verb (`Save`, `Accept`, `Publish`).

### Voice

- Labels are nouns (`"Status"`, `"Sort"`, `"Warehouse connection"`). Headings and buttons use sentence case.
- Plain, factual prose—no reassurance or marketing fluff. Use consistent Satchel terminology from [`PRODUCT.md`](PRODUCT.md). When an action belongs to the CLI, give the exact command.

## Accessibility and responsive rules

- **Zero horizontal page scroll** at `390px` and `1280px`. Grid children inside split views include `min-w-0`. `TableCard` scrolls horizontally within itself.
- **Keyboard:** Full keyboard navigation with visible 2px `accent` focus outlines. `Dropdown` supports arrow keys, Enter, and Esc; `Tabs` follow the ARIA tabs pattern; `⌘K` / `Ctrl+K` opens the command palette globally; Inbox supports `j`/`k`/`a`/`e`/`d` triage shortcuts when no input or dialog is focused.
- **Semantics:** One `<h1>` (`PageHeader`) and `<h2>` section headings per page. Colour is never the sole indicator; statuses pair dots with text labels, and async status/errors use `role="status"` and `role="alert"`.

## Component index

All in `src/components/ui.tsx` unless noted.

| Component | Purpose |
| --- | --- |
| `PageHeader`, `Crumb` | page title, one-line description, `⌘K` hint, primary action; detail breadcrumb |
| `SectionHeading`, `Label`, `.label-caps` | sentence-case section opener with tabular count; muted form/panel sub-label |
| `.card`, `CardHeader`, `CardFooter`, `CardGrid` | clean bordered surfaces and grids |
| `StatGrid`, `StatCell`, `Stat`, `Meter` | hairline stat grids, standalone KPIs, progress bars |
| `TableCard`, `.th`, `.td` | responsive data tables with sentence-case headers |
| `ListDetail`, `ListRow`, `useWide` | responsive list-beside-detail split and elevated selectable rows |
| `FilterSelect`, `SearchInput`, `Segmented`, `Tabs` | uniform-height toolbar filters, search, recessed segmented controls, ARIA tabs |
| `Dropdown`, `MenuItem`, `InfoTip`, `Kbd` | accessible menus with `selected` checkmarks, fixed tooltips, key caps |
| `StatusDot`, `StatusLine`, `StateBadge`, `.badge*`, `TypeBadge`, `GitBadge`, `SourceBadge` | semantic state dots and rare flags |
| `.btn`, `.btn-primary`, `.btn-danger`, `.btn-ghost`, `.btn-sm`, `.input`, `.label` | uniform-height buttons and form inputs |
| `Modal`, `Sheet`, `useSheetParam` | confirmation dialogs and URL-synced side sheets |
| `EmptyState`, `Loading`, `ErrorBox`, `Notice` | standard page and inline feedback states |
| `PanelSection`, `DescList` | detail panel sections and key/value lists |
| `ItemKey`, `ItemLink`, `KeyLines`, `DescribedBy`, `Feedback` | item keys, links, provenance, and thumbs counts |
| `DiffView` (`DiffView.tsx`), `UnifiedDiff`, `DiffStat` (`UnifiedDiff.tsx`) | inline unified diff viewer with `Diff / Preview` toggle and clean diffstats |
| `CodeEditor`, `CodeDiff`, `Pre` (`Code.tsx`), `Markdown` | Monaco editors/diffs, code blocks, rendered markdown |
| `CommandPaletteProvider`, `HeaderActions` (`CommandPalette.tsx`) | global `⌘K` palette and Dashboard `"New"` menu |
| `Icon`, `ICONS`, `Chevron`, `useToast` (`Toast.tsx`), `Logo` (`Logo.tsx`) | unified icon set, toast notifications, brand mark |

## Before shipping

- Works cleanly at `390px` and `1280px` in both light and dark themes with zero horizontal overflow.
- One `btn-primary` CTA per screen, uniform `h-9 sm:h-8` toolbar controls, no ALL-CAPS kickers, no nested cards, and no left-bar accent stripes.
- Loading, empty, error, and role-restricted states are handled.
- `npm run typecheck && npm run lint && npm run build` passes with zero errors, and `impeccable detect --json` reports zero findings.
