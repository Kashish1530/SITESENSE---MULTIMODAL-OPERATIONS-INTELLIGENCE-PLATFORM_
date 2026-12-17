# TabPill Guide

> This guide describes the TabPill pattern used in this codebase. A shared
> implementation lives at `frontend/src/components/common/TabPill.tsx`
> (React + Vite + Tailwind); §2 below lists the pages that still implement
> the same pattern inline.

## 1. What is a TabPill?

A **TabPill** is a pill-shaped (rounded-rectangle) tab button used to switch
between views on the same page without a navigation / reload. One tab is
visually "active" (filled), the rest are "inactive" (outlined / ghost).

A shared **`TabPill` component** is available at
`frontend/src/components/common/TabPill.tsx`, and every tab bar in the app
now uses it (§2). `<select>` dropdowns, clickable KPI cards, list-item
selectors, and single on/off toggles are not tabs and stay as they are.
Usage:

```tsx
import TabPill from '../common/TabPill' // adjust relative path per page

<TabPill
  tabs={[{ id: 'inspection', label: 'Inspection Report' },
         { id: 'detections', label: 'Detection Report', icon: ClipboardCheck, count: 3 }]}
  activeTab={activeTab}
  onChange={setActiveTab}
  ariaLabel="Report views"
/>
```

`tabs` items are `{ id, label, icon?, count? }`; the active pill is filled
(`bg-slate-900 text-white`), inactive pills are outlined white, and the pill
shape is `rounded-full`.

## 2. Existing implementations

| Page | File | Active style | Inactive style | Notes |
|---|---|---|---|---|
| Inspection dashboard | `frontend/src/components/inspections/InspectionDashboard.tsx` (shared `TabPill`) | `bg-slate-900 text-white shadow-xs` (via `TabPill`) | `border border-slate-200 bg-white text-slate-700 hover:bg-slate-50` (via `TabPill`) | Tabs: Overview / All Inspections / Templates / Findings |
| Review queue | `frontend/src/components/inspections/ReviewQueue.tsx` (shared `TabPill`, `size="sm"`) | `bg-slate-900 text-white shadow-xs` (via `TabPill`) | `border border-slate-200 bg-white text-slate-700 hover:bg-slate-50` (via `TabPill`) | Workspace tabs (AI Verification Queue / Inspection Sign-offs / Attributed History, with icons + counts) and the `bare` type filter strip (All / Extractions / Detections / Findings) |
| Report viewer | `frontend/src/components/reports/ReportViewer.tsx` (shared `TabPill`) | `bg-slate-900 text-white shadow-xs` (via `TabPill`) | `border border-slate-200 bg-white text-slate-700 hover:bg-slate-50` (via `TabPill`) | Tabs: Inspection Report / Detection Report |
| Admin settings | `frontend/src/components/admin/AdminSettings.tsx` (shared `TabPill`) | `bg-slate-900 text-white shadow-xs` (via `TabPill`) | `border border-slate-200 bg-white text-slate-700 hover:bg-slate-50` (via `TabPill`) | Tabs: General Settings / Subscription / Model Management / System Configuration (with icons) |
| Policy view toggle | `frontend/src/components/policies/PolicyManagementPage.tsx` (shared `TabPill`, `size="sm" bare`) | `bg-slate-900 text-white shadow-xs` (via `TabPill`) | `border border-slate-200 bg-white text-slate-700 hover:bg-slate-50` (via `TabPill`) | Inside a `rounded-xl bg-slate-100 p-1` container; tabs: Document Reading / Original PDF (PDF only when permitted) |
| Review queue (inspection filter) | `frontend/src/components/inspections/ReviewQueue.tsx` (shared `TabPill`, `size="sm" bare`) | `bg-slate-900 text-white shadow-xs` (via `TabPill`) | `border border-slate-200 bg-white text-slate-700 hover:bg-slate-50` (via `TabPill`) | Filter: All / Pending / Under Review |
| Backend review queue | `frontend/src/components/inspections/BackendReviewQueue.tsx` (shared `TabPill`, `bare`) | `bg-slate-900 text-white shadow-xs` (via `TabPill`) | `border border-slate-200 bg-white text-slate-700 hover:bg-slate-50` (via `TabPill`) | Type filter: All / Finding / Extraction / Detection |
| Platform super admins | `frontend/src/components/platform/PlatformSuperAdmins.tsx` (shared `TabPill`, `bare`) | `bg-slate-900 text-white shadow-xs` (via `TabPill`) | `border border-slate-200 bg-white text-slate-700 hover:bg-slate-50` (via `TabPill`) | Filter: All / Active / Inactive (with counts) |
| Review media pane | `frontend/src/components/inspections/ReviewQueueMediaPane.tsx` (shared `TabPill`, `size="sm" bare`) | `bg-slate-900 text-white shadow-xs` (via `TabPill`) | `border border-slate-200 bg-white text-slate-700 hover:bg-slate-50` (via `TabPill`) | Inside a `rounded-full bg-slate-100 p-0.5` container; tabs: Original / Annotated |

Container pattern (first three rows):

```tsx
<div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3" role="tablist" aria-label="…">
```

Button base pattern:

```tsx
className={`rounded-lg px-4 py-2 text-sm font-semibold transition ${isActive ? ACTIVE : INACTIVE}`}
```

For a fully rounded pill, swap `rounded-lg` for `rounded-full` — the rest of
the pattern is unchanged.

## 3. Anatomy

1. **Tab list container** — flex row, wraps on small screens, separated from
   the content below by `border-b border-slate-200 pb-3`.
2. **Tab button**
   - `type="button"` (never submits a surrounding form)
   - Optional icon (`h-3.5 w-3.5` / `h-4 w-4`) + label, `inline-flex items-center gap-1.5|2`
   - Optional trailing count/badge
3. **Active state** — exactly one tab at a time: filled background, white text.
4. **Panel** — content rendered conditionally below the tab list
   (`activeTab === '…' && (…)`), never by unmounting the tab list itself.

## 4. State pattern

```tsx
type SettingsTab = 'general' | 'subscription' | 'models' | 'system'

const TABS: { id: SettingsTab; label: string }[] = [
  { id: 'general', label: 'General Settings' },
  /* … */
]

const [activeTab, setActiveTab] = useState<SettingsTab>('general')
```

- Tab ids are a string-literal union type — no magic strings scattered in JSX.
- Tabs are declared once as an array and rendered with `map`, keyed by `tab.id`.
- The active tab is the only piece of state; the active panel is derived from it.

## 5. Reference snippet (illustrative — copy verbatim from `ReportViewer.tsx` usage)

```tsx
const reportTabs: { id: ReportTab; label: string }[] = [
  { id: 'inspection', label: 'Inspection Report' },
  { id: 'detections', label: 'Detection Report' },
]

<div role="tablist" aria-label="Report views"
     className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
  {reportTabs.map(tab => (
    <button
      key={tab.id}
      type="button"
      role="tab"
      aria-selected={activeReportTab === tab.id}
      onClick={() => setActiveReportTab(tab.id)}
      className={`rounded-lg px-4 py-2 text-sm font-semibold transition ${
        activeReportTab === tab.id
          ? 'bg-slate-900 text-white shadow-xs'
          : 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
      }`}
    >
      {tab.label}
    </button>
  ))}
</div>

{activeReportTab === 'detections' ? <DetectionReportPage /> : <InspectionReportPanel />}
```

## 6. Accessibility checklist

Current pages already provide:

- `role="tablist"` on the container and `role="tab"` + `aria-selected` on
  each button (`ReportViewer.tsx`, `AdminSettings.tsx`).
- An `aria-label` describing the tab group.
- Real `<button type="button">` elements — keyboard-focusable and operable
  with Enter/Space out of the box.

Known gaps (for future work, not introduced by this guide):

- No `id` / `aria-controls` linking a tab to its `role="tabpanel"` panel.
- No arrow-key navigation between tabs (WAI-ARIA tab pattern). The review
  queue tabs (`ReviewQueue.tsx`) also omit the `role`/`aria-selected`
  attributes — new tab bars should follow the `ReportViewer` version.

## 7. Do / Don't

**Do**

- Reuse the container + button classes above; only the active colour differs
  per page (`slate-900` default, `indigo-600` in admin settings).
- Keep labels short (1–3 words) and put counts in the label, as the review
  queue does, when the count aids scanning.
- Wrap with `flex-wrap` so tab bars degrade gracefully on mobile.

**Don't**

- Don't use a TabPill for navigation between pages/routes, for form actions
  (use a button), or for multi-select filters (use toggles/checkbox pills with
  independent state per pill).
- Don't hard-code a tab's active styles — always derive them from `activeTab`
  so exactly one tab is active.
- Don't render each panel with separate page-level state that resets when
  switching tabs, unless resetting is intended.

## 8. Testing checklist

- Clicking each tab shows its panel and moves the filled style to that tab.
- Only one tab has `aria-selected={true}` at any time.
- Tab bar wraps instead of overflowing on a narrow viewport.
- Keyboard: Tab reaches the active tab; Enter/Space activates the focused tab.
- Existing component tests still pass (e.g. `frontend/tests/` suites covering
  the pages that host tab bars).

## 9. Related shared component: SearchBar

`frontend/src/components/common/SearchBar.tsx` is the shared expanding
search input used by every search field in the app (header global search,
team/users, policies list + in-document, inspections, and the platform
pages). It rests at a collapsed width and animates wider on focus or while
holding a query (`transition-all duration-300`), shows a blue focus ring
with a tinted, slightly scaled icon, and reveals a clear button once text
is entered. Widths are per call site via
`collapsedClassName`/`expandedClassName`; `size="sm"` matches the compact
header search. It renders `type="search"`, so queries should use the
`searchbox` role with the supplied `ariaLabel`.

## 10. Related shared component: NumberOdometer

`frontend/src/components/common/NumberOdometer.tsx` renders live numbers
with rolling-odometer digits and is used by `MetricCard`, the employee
dashboard KPI cards, `ReviewerKpiStrip`, and the platform companies
`CountCard`. Each digit rolls to its new value whenever the value changes
(and rolls up from 0 on mount); non-digit characters (`%`, commas,
decimals) stay static. The full value is available as text via a visually
hidden copy, while the rolling columns are `aria-hidden` with glyphs
supplied by the `.odometer-digit` CSS rule in `src/index.css`, so text
queries keep matching the plain value.

## 11. Related shared hook: useRubberBandScroll

`frontend/src/hooks/useRubberBandScroll.ts` adds a mobile rubber-band
effect to a page scroller: dragging past the top/bottom edge stretches
the content with diminishing resistance (capped at 90px) and it springs
back with a slight overshoot on release. It is touch-only and gated to
coarse pointers below the `lg` breakpoint, so desktop is unchanged. It
is applied to the `<main>` scrollers in `AppLayout` and
`PlatformLayout` (with `overscroll-contain`); attach `scrollRef` to the
scroller and the returned `style`/`className` to its inner content
wrapper.

## 12. Related shared component: OriginPopover

`frontend/src/components/common/OriginPopover.tsx` renders origin-aware
popovers: on open it measures its anchor (the trigger's relative
wrapper) and picks the placement — below/above and left/right — with
the matching `transform-origin`, so the entrance animation (`.popover-in`
in `src/index.css`, disabled under `prefers-reduced-motion`) grows out
of the trigger corner. Used for the header notifications panel and
account menu (`Header.tsx`) and the platform account menu
(`PlatformHeader.tsx`); also cap widths with
`max-w-[calc(100vw-2rem)]` so panels never overflow small screens.
