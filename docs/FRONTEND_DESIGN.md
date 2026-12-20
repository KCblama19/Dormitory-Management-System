# Dormitory Management System — Frontend Design Specification

**Design direction:** Contemporary Institutional Workspace  
**Version:** 1.0 — proposed implementation baseline, November 29, 2026  
**Scope:** Server-rendered Django frontend, shared design system and page patterns

**D11.9 refinement:** The supplied CampusDorm visual reference governs current visual implementation. The existing slate-neutral canvas, white sidebar and panels, charcoal primary actions and light institutional-accent navigation selection are the working palette. Retain real navigation destinations, role-specific dashboard context, semantic inventory states, the approved floor map and native workflows. The prototype's desktop proportions, compact metric hierarchy, table presentation and neutral control treatment guide current refinements. The existing contextual detail architecture and accessible mobile controls take precedence where the reference simplifies workflows. See the D11.9 acceptance report for evidence and necessary deviations.

**D11.9-R administrator dashboard:** The owner's superseding screenshot establishes the control centre section order. Preserve the two metric rows, selected-floor inventory beside pending approvals and reception, side-by-side campus and booking charts, building utilisation and safe recent activity, followed by institutional and operational totals. The existing CampusDorm palette, shared shell and authoritative inventory presentation continue to apply.

This document translates the supplied visual references and the project's previously proposed workspace layout into a single implementation direction. It is not a claim that all features, routes, permissions or metrics already exist. The functional inventory and the current backend are the authorities for actual functionality.

## 1. Design goals and non-goals

- Build a recognizable institutional housing product, not a generic marketing dashboard.
- Make student and staff tasks clear, efficient and accessible.
- Use a consistent visual language across all pages, with distinct compositions for each task.
- Preserve the Django monolith, domain services, forms, policies and existing URL names.
- Use HTML5, Django templates, Bootstrap 5.3, Bootstrap Icons, custom CSS and vanilla JavaScript.
- Do not introduce React, a SPA, a new API layer, another CSS framework or a client-side permissions system for this rebuild.
- No placeholder links, fabricated analytics, decorative dashboards, fake notifications or advertised unsupported operations in the working application.
- Do not duplicate business validation in JavaScript or templates.

## 2. Reference interpretation

The following are user-supplied visual references. Their product names are labels visible in the screenshots, not independently verified product identities.

| Reference | Adopt | Do not copy |
| --- | --- | --- |
| `approve_review_ques_sample1(1).webp` — Elyra | Segmented queue summaries, selected metric states, due-time context, compact date, priority row highlight, primary and secondary record text | Medical terms, logos, patient data, unimplemented sync button, excessive row height |
| `Login_sample(1).webp` — Vlyora | Focused centered form, readable labels, calm spacing, password visibility control, full-width main action, simple secondary link | Sky background, branding, serif logo, commerce sign-in, public registration or unsupported password recovery |
| `forms_sample1(1).webp` — Zanproperty | Grouped fields, progress rail, section headings, contextual guidance, clear form footer | Blue branding, floating mockup frame, unsupported draft functionality or support claims |
| `Dashboard_Sample1.webp` — Biosynthesia | Compact sidebar, low-emphasis navigation, useful summary cards, filter toolbar, dense tables, text status indicators, selection action bar where supported | Purple branding, fictitious trends, unrelated product imagery, destructive bulk actions without existing backend support |
| `workFlow_forms_phone_screens(1).webp` | Stacked fields, compact mobile stepper, clearly selected options | Decorative blue background, tiny text and fixed-height clipping |
| `workFlow_forms_Middle_Screen(1).webp` | Horizontal progress and centered form on medium-width screens | Unnecessarily narrow controls |
| `workFlow_forms_Big_Screen(1).webp` | Vertical progress rail and focused form on wide screens | Excessive empty space, unrelated onboarding steps |
| Earlier DMS workspace concept | Sidebar structure, operational content canvas, breadcrumbs, record directories and accommodation hierarchy | Sample metrics or links interpreted as real functionality |

Reference images are inspiration, not assets to embed in production. Keep the DMS identity distinct; do not copy logos or recreate reference screens pixel-for-pixel.

## 3. Unified design tokens

These are proposed starting values chosen to reconcile the references with the existing green DMS identity. Check them in rendered pages before declaring the design approved. Use the same tokens in public, student and staff layouts.

### 3.1 Color

| Token | Value | Purpose |
| --- | --- | --- |
| Canvas | `#F6F7F5` | Application page background |
| Surface | `#FFFFFF` | Forms, tables, authentication panel |
| Sidebar | `#F1F3F0` | Quiet navigation surface |
| Subtle surface | `#F0F3F1` | Table headings, secondary panels |
| Text | `#202824` | Primary content |
| Text muted | `#59665E` | Secondary text and metadata |
| Border | `#DDE3DF` | Decorative dividers and panel outlines |
| Control border | `#8A978F` | Input boundaries when needed for recognition |
| Primary | `#205C49` | Main actions, active links, selected states |
| Primary hover | `#173D32` | Interactive emphasis |
| Primary soft | `#E7F0EB` | Selected navigation and filters |
| Focus | `#205C49` | Visible keyboard focus with contrasting offset |
| Success | `#21633E` on `#E6F3E9` | Successful or positive states |
| Warning | `#805300` on `#FFF2D8` | Needs attention, pending, deadlines |
| Danger | `#B42318` on `#FCE8E6` | Errors, destructive actions |
| Information | `#245A81` on `#E8F1F8` | Informational states |
| Neutral | `#59665E` on `#EDF0EE` | Inactive or unclassified states |

Semantic colors do not replace the exact status labels from the backend. Do not equate a held or reserved bed with an occupied bed. Define the mapping per domain. Use text plus color and, where useful, icons. Verify contrast for actual pairings; aim for WCAG AA, including focus and control boundaries.

### 3.2 Typography

Use one sans-serif family across the application. Proposed: Inter, self-hosted if licensing/assets permit; system-ui fallback. Keeping the existing Plus Jakarta Sans is also acceptable if rendered comparisons favor it. Do not rely on Google Fonts being reachable.

| Role | Size / line height | Weight |
| --- | --- | --- |
| Page heading | 28px / 36px | 600–650 |
| Section heading | 18px / 26px | 600 |
| Panel heading | 16px / 24px | 600 |
| Body and form labels | 14–15px / 21–24px | 400–500 |
| Table text | 14px / 20px | 400–500 |
| Secondary metadata | 12–13px / 18–20px | 400 |
| Summary value | 28–32px / 36px | 600 |
| Login heading | 28px / 36px | 600 |

Use tabular numerals for counts, dates and occupancy values where appropriate. Avoid tiny low-contrast labels, unnecessary all-caps, oversized greeting headings and unrelated font families.

### 3.3 Layout rhythm

- Spacing scale: 4, 8, 12, 16, 20, 24, 32, 40, 48px.
- Desktop sidebar: approximately 240px wide; desktop topbar: approximately 60px high.
- Desktop content padding: 24–32px; tablet: 20–24px; mobile: 16px.
- Controls: 6px radius; panels/tables: 8–10px; auth panel: 12–16px.
- Standard controls: 40–44px high; compact table actions may be smaller if accessible. Aim for 44px touch targets on mobile; meet accessibility target-size requirements.
- Tables: typically 48–60px per row; queue rows can grow to fit decision context.
- Shadows: none or subtle on ordinary panels; stronger only for dropdowns, offcanvas navigation and dialogs.
- Icons: Bootstrap Icons, consistent stroke/size impression, generally 16–20px. Label important icon-only actions accessibly.

Avoid gradients, glass surfaces, huge pills, floating decorative panels, hover-lift animations and nested cards without a clear reason.

## 4. Authenticated application shell

### 4.1 Desktop

Use the earlier DMS structure, with the sidebar treatment and compact top navigation of reference 4.

- Left sidebar: DMS wordmark, institutional or building context when available, grouped navigation, account area near bottom.
- Main topbar: real breadcrumb trail on the left; date and authorized account controls on the right. A mobile menu toggle appears at smaller widths.
- Main content: page heading, short meaningful description if needed, page-level primary action, then content. Do not repeat the same heading in the topbar and content unnecessarily.
- Use a quiet tinted active navigation item and a strong text color. Distinguish current page with `aria-current="page"`.
- Prefer full usable browser width, not a rounded fake browser frame or an oversized marketing container.
- Page actions stay inside the workspace, not scattered through unrelated dropdowns.

Breadcrumb example: Accommodation / Buildings / North Hall / Floor 2 / Room 204. Each ancestor is a valid, authorized destination when one exists. The final item is plain text/current page. Do not construct breadcrumbs by mechanically splitting the URL or expose inaccessible ancestors.

### 4.2 Date and time

Use a compact readable date in the workspace topbar, following reference 1 (e.g. `Sun, Nov 29`). Render the actual date, never a hardcoded sample. When a page is building/campus-specific, display the appropriate campus-local date and label the relevant timezone for time-sensitive records. For a global dashboard use the configured application timezone unless an explicit selected campus context applies. Confirm the existing timezone policy before implementing. Do not use the viewer's browser timezone to decide check-in deadlines, holds or expiry. An updating clock is optional and not required for MVP.

Queue rows may show a due date, time remaining or overdue indicator only if the source fields and business rules support it. A date-only deadline must not be presented as a timestamp without the service's campus-local calendar interpretation. Do not imply real-time refresh or use a sync indicator unless implemented.

### 4.3 Navigation and roles

Use one shared workspace with permission-aware navigation. The following groups are proposed destinations, not a grant of permission.

| Persona | Likely navigation groups |
| --- | --- |
| Global administrator | Overview, Institution, People, Academics, Accommodation, Allocations, Assignments, Bookings |
| Building manager | Overview, My building, Inventory, Allocations, Assignments, Booking reviews and periods as authorized |
| Building staff | Overview, Building operations, authorized allocation/assignment and booking operations |
| Student | Overview, My profile, Housing, My bookings, Roommates, My accommodation |

Use existing policy checks and verified view access; do not rely only on `account_type`, `is_staff` or hidden links. Institutional staff (`is_staff_member`) is not Django admin staff (`is_staff`). An inactive/unassigned staff profile, missing student profile, locked or suspended account needs a safe appropriate state, not a privileged workspace. Only add routes and actions after they are available and authorized. Do not add fake notifications, waitlists, exports, audit screens, global search, settings or workspace switching without a supported workflow.

### 4.4 Responsive shell

- At Bootstrap lg (992px) and above: persistent sidebar where content allows.
- Below lg: use a Bootstrap offcanvas navigation drawer, shared navigation markup and a clearly labeled menu control.
- On narrow screens: retain page title, primary action, compact breadcrumb/back context and date where useful; avoid crowding the topbar. Wrap or relocate filters/actions.
- Use normal document scrolling by default. Avoid independent nested scrolling regions except where a wide table legitimately needs horizontal scrolling. Ensure focus is not obscured by sticky elements.

## 5. Page pattern library

### 5.1 Dashboard and directory pattern — reference 4 + previous DMS mockup

Dashboard is an overview of the user's actual work, not a promotional hero. Show a small set of role-specific, query-backed summaries, relevant records and a clear next action. Avoid charts unless they provide a meaningful insight and data exists.

A directory (students, staff, buildings, academic years, assignments, bookings) generally includes:

1. Breadcrumb, title and primary action.
2. Optional summary cards for useful counts.
3. Search, filters, sorting where supported, and pagination.
4. One main structured table or appropriate inventory layout.
5. Contextual row actions and clear empty/no-results states.

Summary cards: quiet white panel, thin border, compact label, large count, optional factual secondary label. No fake percentage change, arbitrary period comparison or repeated decorative icons. A count of zero is valid data; missing data is not zero. Use a single strip instead of separate cards for a queue when it serves as a filter.

Data tables:

- Accessible column headings, clear text hierarchy, optional secondary line for ID or related information, subtle row separators.
- Align numeric columns consistently; status is text with a restrained tint. Use real links for record names and a small set of authorized row actions.
- Search and filter are GET forms where appropriate; preserve filter state across pagination. Only offer sorting, tabs and export when implemented.
- Do not add checkbox selection or a floating bulk bar unless the domain supports a corresponding bulk operation and validates all selected records server-side.
- On mobile keep essential columns/actions accessible, with horizontal scrolling or a deliberate compact record presentation. Do not hide critical information without a way to reach it.
- Empty states explain whether there are no records or no matching results, and offer a meaningful permitted action.

### 5.2 Operational queue — reference 1

Use for booking reviews, allocation requests and relevant lifecycle reviews.

- Topbar date, page title, scope and concise queue description.
- One connected summary strip with 3–5 meaningful metrics, e.g. pending review, awaiting response, overdue if supported, approved/rejected as appropriate to the query. Labels must match the real workflow.
- When metrics act as filters, selected segment has a soft green background, stronger text and bottom accent. All segments use consistent denominators/scopes or clearly state their scope.
- Queue table contains useful columns such as request/student, accommodation context, status, submitted/due time and next available action. Show ownership/blockers only when sourced from real fields.
- Selected or high-priority rows may receive a subtle left accent and tint; do not rely on color alone.
- Detail view presents evidence, current status, constraints and allowed decisions before submission.
- Approval, rejection, cancellation and termination are state-changing POST operations with CSRF, server-side permission checks and confirmation/reason fields where the existing contract requires them.
- Do not create a global review aggregator or new status just to match a screenshot. Build queues against existing domain routes first.

### 5.3 Record detail

Use a readable heading, ID, exact status and relevant location/context. Main content can use definition lists, grouped information, related tables or history. A right-side contextual action panel is useful on desktop when a decision needs supporting information; stack on mobile. Avoid a separate card for each field. Show only allowed actions and relevant lifecycle state. Use timelines only when actual events or dates are available.

### 5.4 Housing inventory — DMS signature pattern

The product's distinctive domain is its physical accommodation hierarchy.

- Keep the Campus → Building → Floor → Room → Bed relationship visible through context and links.
- Building detail may show a factual capacity summary and a floor directory. Floor detail can present a room table or accessible room/bed availability grid when data supports it.
- Bed tiles, if implemented, show position, operational condition and reservation/occupancy state using text or accessible names. Provide a legend and a keyboard-accessible detail route.
- Do not imply a real architectural floor plan or spatial ordering not stored in the model.
- Keep occupied, reserved/held, available, maintenance and out-of-service categories distinct according to actual rules. Never calculate occupancy from invented or ambiguous denominators.
- Provide an ordinary list/table alternative if the visualization is difficult to use at small widths or with assistive technology.

### 5.5 Authentication — reference 2

A public/authentication shell differs from the operational workspace but shares all tokens.

- Plain neutral background, no sky photograph, gradients or marketing hero.
- Center a restrained white panel approximately 440–480px wide (responsive), with DMS branding, a clear title, brief explanatory copy, visible labels and full-width main action.
- Use existing identifier fields and Django form validation; do not assume email-only login for students/staff.
- Password visibility toggle is optional vanilla JS with accessible name/state. No social sign-in, public signup, remember-me or password-recovery link unless supported.
- Sign in and Claim account are real existing routes. Preserve existing CSRF and POST logout behavior.
- Show relevant, non-disclosing credential errors and clear field errors. Do not duplicate global messages inside the form.
- Claim flow shows three real stages: Credentials, Identity (date of birth), Password. Inspect claim view context to match exact step keys; never trust the client step indicator for authorization. Do not permit skipping identity verification.

### 5.6 Administrative forms — reference 3

- Clear form title and purpose, then logical sections such as identity, academic or accommodation details.
- Use consistent Bootstrap form labels and widgets, aligned field widths, small helpful text and visible focus.
- Use two columns only for short related fields on sufficient width. Long text, errors and complex fields span the content width.
- Form actions appear in a predictable footer: cancel/back as appropriate, and one primary submit action. Sticky footer is optional if it does not obscure content.
- For single-step CRUD forms, do not invent a wizard just to add a progress bar.
- Add a progress rail only for actual multi-stage operations (e.g. existing account claiming, provisioning or bulk import if verified). A suggested bulk import sequence is upload → validation/preview → confirmation → results, subject to existing import service contracts. No unsupported Save as draft or stage resume controls.
- Render field and non-field errors, preserve submitted input, and keep required markers meaningful. Use correct labels, `fieldset`/`legend` for grouped controls and `aria-describedby` for help/error text.

### 5.7 Guided multi-stage workflows — references 5–7

- Desktop wide: optional vertical step rail left of a focused form content column.
- Tablet: horizontal labeled stepper above the form.
- Mobile: compact progress indicator (e.g. Step 2 of 3), current step name and one-column fields. Do not force all labels into a narrow horizontal row.
- Completed/current/upcoming steps use distinct visual states and text; mark current with `aria-current="step"`.
- Only allow revisiting stages when the server supports it; do not represent a completed step until verified.
- Use native radio/checkbox inputs styled as option tiles only for small meaningful choices; use ordinary selects for long lists.
- Progress derives from the server's actual stage/state, not a client-only counter. Preserve draft data only if supported by the backend.
- Booking and allocation stages depend on configured strategies, holds, approvals and participant confirmations. Inspect existing views/services before defining exact steps. Do not redesign the state machine.

## 6. Frontend architecture

Keep the structure lightweight and compatible with existing Django template paths.

Proposed incremental organization:

```text
templates/
  base.html                     # Common document, assets, blocks
  layouts/
    workspace.html              # Authenticated sidebar/topbar/content
    public.html                 # Public and authentication composition
  includes/
    sidebar.html                # Shared role-aware navigation
    topbar.html
    breadcrumbs.html
    messages.html
    form_errors.html
    form_field.html
    pagination.html
    empty_state.html
    workflow_progress.html
  accounts/                     # Existing view template paths
  profiles/
  accommodation/
  assignments/
  bookings/
  university/                   # Only when routes are implemented
static/
  css/
    base.css                    # Tokens, typography, Bootstrap overrides, focus
    workspace.css               # Shell and shared operational patterns
    components.css              # Tables, forms, summaries, statuses, steppers
  js/
    app.js                      # Small shared progressive enhancements, as needed
  accounts/
    css/claim_account.css       # Retain only if useful; refactor during auth work
```

This is a proposed target, not a demand to create every file on day one. Extract partials when their interfaces are clear and genuinely reused. Keep existing template paths and block names (`title`, `content`, `extra_head`, `extra_js`) compatible while migrating. Preserve template inheritance and don't duplicate mobile/desktop navigation logic. Use Django forms and bound fields rather than recreating validation. Add narrowly scoped view context or context helpers only when necessary; reuse existing policies. Avoid putting expensive queries or business logic in templates.

Bootstrap supplies layout, forms, tables, offcanvas, dropdowns, alerts and dialogs. Override its CSS variables and styles selectively; do not globally restyle every button or use blanket `!important`. Prefer local static assets where possible, especially given institutional network conditions. Verify installed asset versions and licenses before vendoring. JavaScript enhances interactions rather than replacing ordinary link and form behavior. Keep module-specific JS/CSS local when warranted.

## 7. Accessibility, integration and correctness

- Use semantic landmarks, one primary heading, a skip link, keyboard-visible focus, accessible icon labels, proper table headings and descriptive links.
- Test contrast, keyboard order, zoom/reflow, reduced-motion behavior and mobile touch targets. Do not claim accessibility compliance until verified.
- Use existing services, forms and policies to enforce access and state transitions; hide unauthorized actions for usability but keep server checks authoritative.
- Use named URLs and verified arguments, CSRF on POST, safe redirects and consistent Django messages with appropriate levels. Errors should not erase input.
- Ensure role-scoped records, actual account/profile status, correct institutional identifiers and campus-local date logic.
- Do not use sample data as real values. Use fixtures or clearly labeled mockups during design only.
- Review the existing duplicate/legacy templates and modules during their own integration phase. Do not delete blindly.
- Current dashboard references outdated role/profile fields and unsupported namespaces. Claim template has inconsistent step naming and an always-truthy conditional. Fix against actual model/view contracts during their module phases.
- Test ordinary GET render, valid/invalid POST, permission denial, redirects, empty/no-results states, key state transitions and relevant concurrency. URL reversal tests alone do not prove an end-to-end feature.

## 8. First implementation milestone

Phase 4 will build the shared frontend foundation incrementally, not all 70+ template references at once.

1. Establish compatible base document, design tokens and local/verified asset loading.
2. Build public and authenticated workspace layouts with responsive navigation, breadcrumbs, date, messages and account controls. Only render verified available destinations.
3. Establish basic form, table, status, empty and pagination patterns against real existing pages.
4. Validate the foundation at desktop (1440/1280px), tablet (768px) and mobile (390/320px) widths, and with keyboard navigation.
5. Implement accounts/authentication, profiles/onboarding, accommodation, assignments/allocations, roommates, bookings and remaining lifecycle operations in the existing roadmap order; finalize role dashboards once their data sources are in place.
6. Update `FEATURE_INVENTORY.md` as each operation is connected and verified. Commit and push at verified milestones.

## 9. Design acceptance criteria

A page is ready when it:

- Looks like the same DMS as every other page (tokens, typography, shell and controls).
- Uses the appropriate page pattern for its actual task, not arbitrary card grids.
- Provides valid navigation and real authorized actions, with no fake metrics or dead links.
- Shows useful scope, exact states, validation and appropriate dates.
- Handles empty, invalid and permission-restricted situations without misleading the user.
- Works on narrow and wide screens, with keyboard and accessible labels.
- Passes relevant rendering and workflow tests, with remaining limitations recorded.

## 10. Decisions and limits

The screenshots define preferences, not exact CSS measurements or verified product specifications. The green palette, proposed typeface, dimensions, breakpoints and file layout are design decisions made to unify the references and should be adjusted after rendered review. The reference images have not been reproduced as production assets. No new backend capability, final permissions matrix, draft workflow or data metric is asserted here. The final implementation must be checked against the actual repository and its test results. The previous Codex AGENTS.md is not the authority for this rebuild.
