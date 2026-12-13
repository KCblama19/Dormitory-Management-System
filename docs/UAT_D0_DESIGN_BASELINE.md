# UAT-D0 component and design baseline

The baseline uses `feature/production-readiness` at `1032c0bca615472e326d6ef59e3bfafe07e693e9` with the working UAT acceptance tests and the owner's existing landing-page edit. The supplied CampusDorm design specification and the checked-in frontend guide establish the design direction. The requested `docs/PRODUCT_UI_UX_STANDARD.md` was absent from the working tree and Git index.

| Existing component | Source and reuse |
| --- | --- |
| Design tokens and Bootstrap | `static/css/base.css`, `static/css/components.css`, and `templates/base.html` already define the green brand and load Bootstrap 5.3.3 and Bootstrap Icons 1.11.3. Use the existing spacing, typography, control-height, focus, and semantic color variables. |
| Workspace and profile navigation | `templates/layouts/workspace.html`, `static/css/workspace.css`, and the profile layout in `static/css/components.css` provide an authenticated shell, breadcrumbs, desktop sidebar, mobile offcanvas and scoped local navigation. Keep these shared entry points. |
| Forms and status | `templates/includes/form_field.html` uses Django's bound field groups. `static/css/components.css` styles Bootstrap and native widgets, panel sections, field errors, and the shared `.dms-status` tones. |
| Directories and tables | Accommodation records and the student, staff, assignment and booking directories use normal links and tables in bounded responsive wrappers. Keep the table layout and each page's current actions. |
| Enhanced selects | `static/js/enhanced-select.js` retains native select values while enhancing eligible fields with keyboard navigation, search and a popover. Multiple and explicitly native selects remain native. |
| Record drawers | `static/js/record-drawer.js` and the shared native dialog render booking and bed fragments. Full-page links remain available independently of drawer JavaScript. |
| Guided progress | `templates/includes/workflow_progress.html` renders state supplied by claim and import views. Imports also provide a separate compact mobile progress section. |
| Allocation and booking | Existing allocation workspace panels, exact mapping controls and booking discovery or review templates keep their view and service contracts. Narrow allocation grids and response text are the relevant D1 surfaces. |

The source baseline identifies repeated progress information in the shared step list and progress bar, a viewport-only form breakpoint that misses narrow panels inside a wide desktop shell, a drawer grid that overrides the common mobile stacking rule, unconstrained name wrapping in directory cells, and verified malformed Unicode in the staff booking building options, booking summary and accommodation bed impact list. D1 targets the existing CSS, progress partial, native claim date widget and those text sources. Filtering, row-click behavior, navigation changes and module redesigns are later checkpoints.

## Captured screens

Fresh Chrome used anonymous access for `/accounts/claim/` and a fictional administrator for the allocation workspace with a selected building, assignment directory, student directory, booking review building chooser, and a reserved-assignment detail. The 31 baseline PNGs are named `before-<screen>-<width>.png` in the task's visualization folder `uat-d`. The first five screens were captured at 1440, 1280, 1024, 768, 390 and 320 CSS pixels at device scale 1. The reserved detail was captured at 1440. Chrome loaded the existing pinned Bootstrap assets from a temporary localhost cache because the CDN load was unreliable inside the test profile. The source URLs and dependencies remained unchanged.

The sampled screens had zero outer horizontal overflow. Inspection at 1280 showed allocation inputs with different vertical starting positions when Django placed one field's help text above it. At 320, the claim page displayed both a progress bar and the step indicators, consuming space above the form. The captured fixture did not reproduce overlapping fields. Owner-reported overlaps remain a separate reproduction case.
