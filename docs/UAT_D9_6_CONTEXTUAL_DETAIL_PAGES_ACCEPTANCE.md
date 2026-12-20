# UAT-D9.6 contextual detail workspace acceptance

## Baseline and boundaries

The starting point was `feature/production-readiness` at `263c4ae1def6b6974fd59682fd1559a5823161ed`, the D9.5 acceptance commit. D9.5 recorded 1,491 passing PostgreSQL tests. The working tree already contained an owner edit to `templates/landing_page.html` and seven untracked files. The checkpoint preserves those changes, the development database and `.env`. Verification used a throwaway PostgreSQL 18 cluster and fictional fixtures. There are no schema migrations or dependency changes.

## Implementation

- `apps/accommodations/views/records.py` adapts Campus, Building, Floor, Room and Bed to the shared workspace. It builds record-level counts, provides scoped and paginated related reads, resolves configuration inheritance, and preserves existing action policy and drawer responses.
- `templates/accommodation/detail*.html` and `static/css/contextual-detail.css` provide the identity row, metrics strip, native disclosure, server-rendered section links, primary workspace and aligned glance panel. The shared shell and standalone bed-configuration catalog retain their existing layout.
- `templates/accommodation/records_table.html`, `floor_inventory.html` and `templates/includes/record_action.html` adapt the existing tables, filters and drawer controls for a contextual parent. Floor map and table show whole-room totals while bed filters select which matching positions are displayed.
- `apps/accommodations/tests.py` covers the four canonical workspaces, compact Bed, empty inventory, section selection, permissions, state and inheritance, same-name cross-scope fixtures, filter context and bounded query growth. Existing assertions now check the consolidated Commitment column and distinguish whole-room totals from matching positions.
- `docs/PRODUCT_REQUIREMENTS_TRACEABILITY.md` adds CD-032 through CD-034.

### Domain adaptations

Campus shows its actual timezone and grace-period settings. Building shows the recorded allocation method and default bed configuration. The operational allocation workflow continues to offer all authorized methods. Floor distinguishes condition and restriction, and includes inherited or overridden configuration. Its Bed positions section counts all persisted positions and labels retired beds. Room shows its inherited floor condition in the glance panel. Its bed table identifies the commitment safely and authorized assignment sections expose the real scoped resident records. Room History uses terminal assignment records, including those originating from transfers when applicable. Physical totals exclude retired positions. Occupancy divides checked-in physical positions by non-retired physical positions and shows an em dash for an empty denominator. Campus allocations are read directly within the campus, and request detail links and building-scoped directory links use the canonical authorization paths. Created and updated dates use valid campus timezones.

## Verification

- Django system and migration-drift checks passed. Git whitespace validation and syntax checks for the existing workspace, drawer and filter scripts passed. The checkpoint changes no JavaScript.
- The focused PostgreSQL suite passed 26 tests in 9.451 seconds.
- The full serial PostgreSQL regression passed all 1,495 tests in 361.549 seconds.

The full regression uses the D9.5 test-only MD5 password hasher and PostgreSQL options `jit=off`, `enable_nestloop=off` and `statement_timeout=120000`. The P13.3 allocation planner issue and historical incident dispositions remain as recorded. [P13.3 production-readiness roadmap](PHASE_13_PRODUCTION_READINESS.md)

## Browser evidence

Authenticated Chrome captured Campus, Building, Floor and Room at 1440, 1280, 1024, 768, 390 and 320 CSS pixels. All 24 default views had one active section, a visible glance region and no page-level horizontal overflow. Desktop captures also cover the collapsed sidebar. Full-height 390px views show that the glance panel follows the main workspace, with table overflow confined to its own scrollable region.

Browser actions verified opening the configuration disclosure with Space, opening a Bed drawer and closing it with Escape, and direct canonical Bed and reconfiguration navigation with scripting disabled. Floor switching preserved the matching search and Map/Table mode while clearing an incompatible room filter. Browser Back, Forward and refresh restored the selected floor view or related section. The fictional workflow run added a room through its dialog, saved a building edit, submitted building setup that created one floor with two rooms and four beds, reviewed and confirmed room reconfiguration that retired an excess bed, and confirmed floor maintenance. The fixture records changed during these checks, so some supplemental screenshots show the edited name or maintenance state. The checked Chrome runs reported no document or uncaught script errors.

Captures are in the Codex task's local output folder `C:/Users/abrah/Documents/Codex/2026-12-17/implement-uat-d9-6-contextual-detail/outputs/browser/`. The filenames below are relative to that folder. The four example layouts were compared with the supplied references for order, alignment, action placement, child-first content and use of the neutral palette, within CampusDorm's existing shell.

| Entity | Baseline desktop | Redesign desktop | Responsive captures |
| --- | --- | --- | --- |
| Campus | `before-campus-1440.png` | `after-campus-1440.png` | `after-campus-{1280,1024,768,390,320}.png` |
| Building | `before-building-1440.png` | `after-building-1440.png` | `after-building-{1280,1024,768,390,320}.png` |
| Floor | `before-floor-1440.png` | `after-floor-1440.png` | `after-floor-{1280,1024,768,390,320}.png` |
| Room | `before-room-1440.png` | `after-room-1440.png` | `after-room-{1280,1024,768,390,320}.png` |

| Scenario | Captures |
| --- | --- |
| Collapsed sidebar | `collapsed-{campus,building,floor,room}-1440.png` |
| Full-height mobile and long names | `mobile-full-{campus,building,floor,room}-390.png`, `mobile-full-long-floor-320.png`, `campus-long-unicode-390.png` |
| Empty inventory, disclosure and scoped related sections | `campus-empty.png`, `building-expanded.png`, `campus-allocations.png`, `room-assignments.png`, `room-history.png` |
| Floor inventory and navigation | `floor-table.png`, `floor-positions.png`, `floor-scoped-switch.png`, `floor-200-percent-equivalent.png` |
| Bed state and drawer | `room-bed-states.png`, `room-bed-drawer.png`, `bed-detail.png`, `bed-canonical-scripts-disabled.png` |
| Building and room workflows | `building-setup-populated-plan.png`, `building-setup-generated.png`, `building-edited.png`, `floor-add-room-dialog.png`, `floor-added-room.png`, `room-reconfigure-review.png`, `room-reconfigured.png` |
| Maintenance and no-script views | `floor-maintenance-confirmation.png`, `floor-maintenance.png`, `room-settings-scripts-disabled.png`, `room-reconfigure-scripts-disabled.png` |

Owner visual approval and screen-reader verification are pending. Chrome evaluated the 200% layout with a 720 CSS pixel viewport at 2× scale, equivalent to the available desktop layout width. Chrome's zoom menu was outside this run. Long Chinese and English fixture text was verified at narrow widths. The existing shell marks language switching as unavailable, so a translated interface could not be exercised.
