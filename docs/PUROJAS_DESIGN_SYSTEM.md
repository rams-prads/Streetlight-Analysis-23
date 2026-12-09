# PUROJAS Design System

**Status:** Signed off · 2 Dec 2026 · build phase 0 under way
**Applies to:** every screen of the PUROJAS console (`frontend/urban-console`) — staff, citizen and Super Admin
**Brand source:** [TYPOGRAPHY_AND_DESIGN_SYSTEM.md](TYPOGRAPHY_AND_DESIGN_SYSTEM.md) sections 1–4 (Hake Technologies) stay the source for brand colours and fonts. This document replaces that file's section 8 template for the app. The Hake file itself is not changed.

It records the decisions made in four design rounds and is the specification the rebuild follows, phase by phase (section 9).

---

## 1. Why this redesign

An audit of the console on 2 Dec 2026 found:

| Finding | Evidence |
| --- | --- |
| No shared foundation | 78 stylesheets use 187 colours, 69 font sizes, 45 corner radii and 127 shadows |
| The brand drifted | The app runs on generic blue `#2563eb` and grey; the Hake palette (navy, teal, saffron, cream) appears only on the login and printed papers. Section 8 of the Hake document prescribes the blue/grey and pink-avatar template the screens copied |
| Too much chrome | Government strip + top bar + page header with its own Refresh and period buttons take about 190px before content; some pages repeat their title and Refresh |
| Too many numbers | Paise on overviews (`₹9,820.79`), two-decimal percentages (`14.36%`), decimal hours (`510.4`), Western grouping (`₹2,500,000`) |
| Tables that don't fit | Addresses wrap to four lines, columns cut off on the right, the search box squeezed to an icon |
| Inconsistent patterns | Property Tax and Water homes, and the two citizen portals, use different layouts for the same job |
| Jargon and noise | "Postgres RLS Enforced", "SLA", "Cycle 2026-12", "slug", "bill(s)", initials avatars, decorative charts |

Reference systems consulted: India's [UX4G](https://www.ux4g.gov.in/foundations/typography) (16px body minimum; GIGW 3.0 and WCAG 2.1 AA mandatory for Government of India services), [GOV.UK Design System](https://design-system.service.gov.uk/components/summary-list/) (summary list, task list, error summary, confirmation), [USWDS](https://designsystem.digital.gov/design-tokens/) (tokens on an 8px grid), [Singapore SGDS](https://designsystem.tech.gov.sg/components) and Australia's [GOLD](https://gold.designsystemau.org/) (one shared component set for all services), and [21st.dev](https://21st.dev/community/components/explore/sidebar-components) sidebar and dashboard shells as visual reference only (they are React components and are not used in this Angular app).

---

## 2. Principles

1. **One answer first.** Every screen opens with the sentence or figure the person came for; detail follows.
2. **Calm for citizens, fast for staff.** One system, two densities: comfortable for citizens and phones, compact for office desktops.
3. **The brand, made accessible.** Hake colours, in shades that meet WCAG 2.1 AA.
4. **Fewer, rounder numbers.** Exact amounts only where money changes hands.
5. **Plain words.** The official term appears once, in brackets, where it matters legally.
6. **One way to do each thing.** Same frame, same parts, same patterns in every module.

---

## 3. Foundations

All values live as CSS custom properties in one tokens file (`src/styles/_tokens.scss`, prefix `--pj-`). Components never use a raw colour, size or shadow.

### 3.1 Colour

#### Brand and text

| Token | Hex | Job |
| --- | --- | --- |
| `--pj-navy` | `#0E3A52` | Body text, headings, main buttons, the government strip |
| `--pj-navy-hover` | `#0A2C3E` | Main button hover and pressed |
| `--pj-night` | `#071532` | Sidebar background (brand "app sidebar") |
| `--pj-teal-ink` | `#187C70` | Links, selected states, focus ring (Hake teal `#1B8C77` darkened 20% toward navy) |
| `--pj-saffron` | `#D98A2B` | The one highlight: current-page marker, a key-figure accent. Never carries meaning alone, never text on a light background |
| `--pj-slate` | `#4D7285` | Secondary text, labels, placeholders (Hake mist `#80A0AF` darkened 45% toward navy) |
| `--pj-sidebar-ink` | `#9FB3C8` | Icons and labels on the sidebar |

#### Surfaces and lines

| Token | Hex | Job |
| --- | --- | --- |
| `--pj-canvas` | `#F7F5F1` | Page background (Hake page cream) |
| `--pj-surface` | `#FFFFFF` | Panels, tables, cards, fields |
| `--pj-line` | `#E5DFD2` | Panel and card borders, dividers (Hake panel beige; decorative) |
| `--pj-line-soft` | `#EFEAE0` | Row dividers, progress-bar tracks (decorative) |
| `--pj-control-line` | `#8C8371` | Borders of fields and outlined buttons (must reach 3:1, WCAG 1.4.11) |
| `--pj-selected` | `#E4F1EF` | Selected row, selected filter chip |

#### Status (tag background + text)

| Status | Background | Text | Used for |
| --- | --- | --- | --- |
| Done | `#E8F1EA` | `#347845` | Paid, approved, closed |
| Pending | `#FAF1E6` | `#98611E` | Due, waiting, in progress |
| Problem | `#F6E7E6` | `#B23A2E` | Arrears, late, rejected, errors |
| Information | `#E4F1EF` | `#177765` | Neutral notes, filters |
| Neutral | `#EFEAE0` | `#0E3A52` | Draft, not started |
| Confirmation panel | `#2F6E3F` | `#FFFFFF` | Payment received and other completed money actions |

Status is always a word (and where useful an icon) as well as a colour.

#### Contrast (WCAG 2.1, computed)

| Pair | Ratio | Rule |
| --- | --- | --- |
| Navy on cream / on white | 11.05 / 12.03 | Any text |
| White on navy / on night | 12.03 / 18.07 | Any text |
| Teal ink on cream / on white | 4.64 / 5.05 | Links and text |
| Slate on cream / on white | 4.75 / 5.17 | Secondary text |
| Slate on `#EFEAE0` | 4.31 | **Not allowed**: secondary text never sits on the beige tint |
| Sidebar ink on night | 8.39 | Sidebar text and icons |
| Saffron on night | 6.56 | Current-page marker |
| Status texts on their backgrounds | 4.62 – 4.94 | Tags |
| White on confirmation green | 6.13 | Confirmation panel |
| Control line on white / cream | 3.75 / 3.44 | Field and button borders |
| Teal ink on navy | 2.38 | Focus ring therefore sits 2px outside the control, against the page |
| Navy on saffron | 4.37 | **Not allowed** for normal text |
| Raw Hake teal, green, mist, saffron on cream | 3.81, 3.76, 2.55, 2.53 | **Not allowed** as text; use the darkened tokens |

### 3.2 Typography

- **Family:** Noto Sans; Noto Sans Telugu, Devanagari and Bengali for Indian scripts; JetBrains Mono only for identifiers (property, consumer, receipt and complaint numbers) and coordinates.
- **Weights:** 400 and 600 only. The 700 weight is no longer loaded.
- **Figures:** tabular (`font-variant-numeric: tabular-nums`) in tables, figures and amounts.
- **Case:** sentence case everywhere; no uppercase labels.

| Token | Size | Line height | Weight | Use |
| --- | --- | --- | --- | --- |
| `--pj-text-display` | 2rem (32px) | 1.2 | 600 | Citizen page titles |
| `--pj-text-title` | 1.5rem (24px) | 1.3 | 600 | Staff page titles |
| `--pj-text-heading` | 1.25rem (20px) | 1.35 | 600 | Section headings |
| `--pj-text-lead` | 1.125rem (18px) | 1.45 | 600 | Card titles, the one-sentence answer, key figures in compact density |
| `--pj-text-body` | 1rem (16px) | 1.5 | 400 | Body text, forms, citizen tables |
| `--pj-text-small` | 0.875rem (14px) | 1.45 | 400 | Staff tables and dense lists (compact density only) |
| `--pj-text-caption` | 0.75rem (12px) | 1.4 | 400 | Captions and helper notes only; the floor, never body text |

All sizes are in rem so the text-size control (section 4.1) scales the whole interface.

### 3.3 Spacing, corners, elevation

- **Spacing** on an 8px grid with a 4px half step: `--pj-space-1` 4px, `-2` 8px, `-3` 12px, `-4` 16px, `-5` 24px, `-6` 32px, `-7` 48px, `-8` 64px.
- **Corners:** `--pj-radius-sm` 6px (buttons, fields, tags' container), `--pj-radius-md` 10px (panels, cards, tables), `--pj-radius-full` (tags, toggles).
- **Elevation:** panels and cards use a 1px `--pj-line` border, no shadow. Two shadows only: `--pj-shadow-float` for menus, the side panel and toasts; `--pj-shadow-dialog` for dialogs.

### 3.4 Density

| | Comfortable | Compact |
| --- | --- | --- |
| Where | All citizen screens; every screen below 1024px or on touch screens | Staff screens at 1024px and wider with a mouse (`pointer: fine`) |
| Control height | 48px | 36px |
| Table row | 56px | 40px |
| Table text | 16px | 14px |
| Touch targets | At least 44 × 44px | 36px allowed (mouse only) |

### 3.5 Breakpoints and layout

Mobile-first with `min-width` queries only (AGENTS.md 3.3): base 375–767px, then 768px, 1024px and 1440px. No horizontal page scroll at any width. Grids use `repeat(auto-fit, minmax(…, 1fr))`. Reading and form columns cap at 720px; tables use the full width.

### 3.6 Motion

| Token | Duration | Use |
| --- | --- | --- |
| `--pj-motion-fast` | 120ms | Hover, press |
| `--pj-motion-base` | 200ms | Menus, dropdowns, toasts |
| `--pj-motion-panel` | 280ms | Side panel, sheets, sidebar |

Closing runs at about two-thirds of the opening time. Easing `cubic-bezier(0.2, 0.8, 0.2, 1)`. No decorative motion: no count-up numbers, scroll reveals or bounces. With `prefers-reduced-motion: reduce`, transitions are removed.

### 3.7 Icons

Remix Icon (already loaded), line style only, sizes 16 / 20 / 24px, through the existing `app-icon` component. Decorative icons are hidden from screen readers; icon-only buttons carry a label. No initials avatars in lists or tables; the account menu keeps the person's initials.

### 3.8 Light only

There is no dark interface anywhere, including the City Map's panels. The City Map keeps its **Dark base map** (charcoal with grey streets) as one base map choice; choosing it changes only the map.

---

## 4. The frame

Every role, including Super Admin, uses the same frame.

### 4.1 Government strip

32px, navy, white 12px text.
- **Left:** "Government of {state} · {city}" (names come from the tenant data; nothing hard-coded).
- **Right:** "Skip to content" (first keyboard stop), text size **A- / A / A+** (root size 87.5% / 100% / 112.5%, remembered on the device), language switch.
- **Phones:** short city name, A+ and language.

### 4.2 Top bar

56px, white, `--pj-line` bottom border: PUROJAS mark and name, service switcher, global search (field at 1024px and up, icon below), account menu. Tenancy level appears only as a tooltip, never as a pill (AGENTS.md 3.2).

### 4.3 Sidebar

- **Colours:** night navy; sidebar-ink icons and labels.
- **Current page:** white text, a 10% white wash and a 3px saffron marker on the left.
- **Behaviour (1024px and up):** rests at 72px as icons and opens to 260px over the page on hover or keyboard focus, as built in v1.20–v1.22. The pin keeps it open beside the page.
- **Below 1024px:** a slide-in drawer from the menu button.

### 4.4 Page header

- **Left:** title (24px staff, 32px citizen) and one line saying what the page is for.
- **Right:** at most one main action, plus one optional secondary action.
- **Not in the header:** no Refresh button and no period picker. Lists show "Updated 4:30 pm" with a refresh icon in their filter bar. A period picker sits in the filter bar of pages where the period matters.

---

## 5. Components

Built once as standalone Angular components under `src/app/shared/ui/`, used by every module. Add/edit forms and the side panel are separate components under each feature's `dialogs/` folder (AGENTS.md 3.2).

| Component | Specification |
| --- | --- |
| Button | Main: navy fill, white 600 text, `--pj-radius-sm`; one per screen. Secondary: white with `--pj-control-line` border. Tertiary: teal-ink text. Destructive: problem-red text or fill, always confirmed. Labels start with a verb ("Take payment"), never "Submit" or "OK" |
| Link | Teal ink, underlined, 3px offset |
| Text field, select | Label above, optional hint below the label, error text above the field in problem red, field border `--pj-control-line` (2px red when in error). Placeholders are examples, never labels |
| Checkbox, radio, toggle | 20px marks in 44px targets; toggle uses navy when on |
| Focus | 2px teal-ink outline with 2px offset on every focusable element; never removed |
| Search and filter bar | One search field (mandatory on every list, AGENTS.md 3.1/3.2), one "Filters" button showing the count of active filters, active filters as removable chips, "Updated" time with refresh icon |
| Table | At most 5–6 columns; the first column carries the identity on two lines (name or address, then number in slate); numbers right-aligned in tabular figures; money as whole rupees; one status tag column; whole row clickable; no sideways scroll at 1024px (columns drop by priority below that) |
| Pagination | "Showing 1 to 20 of 25 properties", rows per page 5 / 10 / 20 / 50, previous and next (the AGENTS.md 3.2 counter, naming the items in place of "entries"; see section 10) |
| Status tag | Pill, 12px 600 text, colours from 3.1, always a word |
| Summary list | Label and value rows (GOV.UK pattern) for record details |
| Figure | Label, value (short amount or whole number), one context line; at most three in a row; no figure without a reason to act on it |
| Progress bar | 6px, navy fill on `--pj-line-soft`, whole percentage beside it; problem red only below a stated threshold, with the word "low" |
| Task list ("Needs your attention") | Row per task: plain name, count or a status tag, chevron; opens the filtered list |
| Side panel | Opens from the right over the list, 400px wide (full screen below 768px); title, status tag, summary list, one main action, links to the full record and related actions; Esc closes; focus returns to the row |
| Dialog | Only to confirm something that cannot be undone; says what will happen and what it affects; the safe choice is the default |
| Toast | Bottom of screen, navy, 5 seconds, optional Undo; for small saves only, never for money or errors |
| Confirmation panel | Full-width panel in confirmation green with the receipt or reference number in mono, followed by what happens next and a download link |
| Empty state | Icon, one-line headline naming the space, one sentence, one action |
| Loading | Skeleton shapes in the final layout (no spinner, no layout jump); a 3px progress line under the top bar for actions |
| Error state | What failed, that work is safe, what to do, a "Try again" button and the help desk contact from tenant settings |
| Step-by-step form | One group of questions per screen, "Step 2 of 5", Back link, "Check your answers" summary list with Change links before sending, confirmation panel after |

---

## 6. Content rules

### 6.1 Numbers

| What | Rule | Example |
| --- | --- | --- |
| Money on overviews and figures | Below ₹1,00,000 whole rupees; ₹1,00,000 to below ₹1 crore in lakh with one decimal; ₹1 crore and above in crore with one decimal; drop a trailing ".0" | ₹27,456 · ₹1.9 L · ₹2 L · ₹2.7 Cr |
| Money in staff tables | Whole rupees, Indian grouping | ₹18,727 |
| Money where it changes hands | Exact to the paisa: bills, receipts, payment screens, the amount due in a record panel | ₹18,726.81 |
| Money in the accounting books | Exact to the paisa in vouchers, ledgers, cash and bank book and trial balance: Debit and Credit columns without ₹, blank for nothing; balances carry Dr or Cr | 9,62,500.00 · 1,08,09,860.00 Dr |
| Grouping | Indian lakh/crore everywhere | ₹25,00,000 (not ₹2,500,000) |
| Percentages | Whole numbers; "under 1%" between 0 and 1; never "100%" until it is complete (99.5–99.9 shows 99%) | 64% |
| Durations | Whole units in words | 21 days late · 3 hours late |
| Water use | One decimal with unit | 14.7 kL |
| Credit | Words, not a minus sign | ₹500 in advance |

Short amounts carry the exact amount for screen readers and in a tooltip.

### 6.2 Dates and times

"13 Dec 2026" on screen; month ranges "Oct 2026 – Mar 2027"; financial years "2026–27"; times "4:30 pm". Telugu screens use Telugu month names. Printed legal documents keep the format they are required to use.

### 6.3 Voice

Plain words for everyone. Speak to the person ("your bill"); sentence case; no "please", no exclamation marks, no "successfully". Errors say what happened and what to do. Plurals are written out ("1 bill", "5 bills").

### 6.4 Word list

| Today | Use instead |
| --- | --- |
| Complaints past SLA; Hours over 510.4 | Late complaints; 21 days late |
| Cycle 2026-12 | December 2026 bill |
| Collection efficiency 84.48% | Collected so far: 84% |
| Demand; DCB | Amount billed; Billed, collected, still due |
| 5 bill(s) · 4 receipt(s) | 5 bills · 4 receipts |
| UPIN | Property number (UPIN) the first time on a screen, then Property number |
| Mutation | Change of owner (mutation) the first time, then Change of owner |
| Tenant; Sub-tenant; Slug | State; City; Web address name |
| Postgres RLS Enforced; Level 0/1/2 on the login | Removed |
| 13-12-2026; 2026-12 | 13 Dec 2026; Dec 2026 |

---

## 7. Screen patterns

### 7.1 Staff home

One-sentence answer under the greeting ("₹2.7 lakh still to collect this half-year. 6 things need you today."), the main action on the right, "Needs your attention" task list, at most three figures, wards as progress bars sorted lowest first. Property Tax and Water homes follow the same pattern.

### 7.2 Register

Page header, filter bar, table, pagination (the AGENTS.md four-part structure, restyled). Clicking a row opens the side panel; "Full record" opens the record page.

### 7.3 Citizen portals

Property Tax and Water keep separate citizen portals with one shared layout that uses the width of the page, as government service sites do: greeting; a water-blue band with what you owe and one Pay button (green when nothing is owed); a grid of service tiles, each with an icon; the figures and navy-blue charts (half-year tax, monthly water), shown on the home page and again on Bills and receipts; then the state of each item (Paid / Due / Late) as lists, side by side from 1024px. Page width up to 90rem, comfortable density, 32px titles. Section headings carry a short saffron rule. Long forms step by step, with the list of steps beside the form on a desktop; Pay and Send meter reading stay one page.

The band, tiles and charts use the citizen accent tokens (`--pj-water*`, `--pj-blue*`, `--pj-clear*`, `--pj-amber`, `--pj-violet`, `--pj-mint`); staff screens do not.

### 7.4 City Map

The night-navy rail carries the map's tools (Layers, Legend, Search, Places; Data for administrators), so the map takes the full width. Panels and the passport card use the light tokens of this document. Base maps: Light, Dark (charcoal, grey streets), Streets and Satellite. The moon/sun interface switch and the dark panel styles are removed.

### 7.5 Super Admin

Same frame and components; only its menu differs. The red cube logo, its own top bar and the pink initials avatars are removed.

All admin screens take their look from one stylesheet, `src/styles/admin/` on the tokens: `_base.scss` draws the shared vocabulary (headers, buttons, forms, tables, dialogs, figures, tabs) and the `_screens-*.scss` files keep only each screen's layout. Admin components have no stylesheets of their own. Rebuilding the admin lists on the shared components can follow screen by screen.

---

## 8. Accessibility checklist

- WCAG 2.1 AA and GIGW 3.0.
- 16px body text, 12px floor.
- Contrast as in 3.1.
- Visible focus on everything.
- Full keyboard use, including the side panel and dialogs.
- Skip link and text-size control in the government strip.
- `lang` set per language.
- Status never by colour alone.
- 44px touch targets on touch screens.
- Reduced motion honoured.
- Every form field labelled.
- Errors announced and linked from an error summary.

---

## 9. Build plan

Each phase ships on its own: version bump, screenshots, and a review before the next phase starts.

| Phase | Delivers | Done when |
| --- | --- | --- |
| 0. Foundations | Tokens file, base styles, fonts (400/600), number and date formatters, a check that fails a build if a stylesheet uses a raw colour outside the tokens file | Tokens in place; formatters tested; check runs in the pre-push hook |
| 1. Frame | Government strip with skip link and text size, top bar, night-navy sidebar, page header, for every role including Super Admin | Every route shows the new frame at 375, 768, 1024 and 1440px with no sideways scroll |
| 2. Components | Section 5 components in `shared/ui/` | Each component shown in every state on a component page |
| 3. Property Tax (staff) | Home, registers, record panel, collection, cases | Section 7.1–7.2 patterns, word list applied |
| 4. Water (staff) | Same as phase 3 | Same |
| 5. Citizen portals | Property Tax and Water citizen portals on one full-width layout; step-by-step applications | Same layout in both; comfortable density |
| 6. City Map | Rail tools, light-only panels, base map list with Dark kept | Dark interface switch removed |
| 7. Super Admin | All admin screens on the shared frame and components | Old admin stylesheets removed |
| 8. Clean-up | Last old stylesheets moved to the tokens; the legacy exception list removed; AGENTS.md 3.2 points to this document (the Hake file stays the brand source) | Raw-colour check passes for the whole app |

---

## 10. Decided at sign-off

- The date shown in the government strip today is dropped to make room for the accessibility tools.
- The pagination counter names the items ("Showing 1 to 20 of 25 properties") instead of the word "entries"; AGENTS.md 3.2 says the same.
- Not in scope: an app-wide dark interface, and a combined citizen home across services (both declined in the design rounds).
