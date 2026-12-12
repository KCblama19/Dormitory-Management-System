# V10-R post-alignment acceptance

2026-12-13 · feature/frontend-rebuild

Start at `f97636612689f838d3c0487c0d21ddd362f808b1`. Both V10 `a0c5bc0` and main `9b82c3996950f14f7941854c2443a64287cc674d` are ancestors. The ending checkpoint is the commit introducing this report, retrievable with `git log -1 --diff-filter=A --format=%H -- docs/V10_POST_ALIGNMENT_ACCEPTANCE.md`.

## Evidence and scope

The original V10 report retains the 46-reference mapping. The local V10 directory ending in 378a02af9a7b contains 46 PNG reference copies, contact sheets and route captures. This pass reused the mapping and component decisions. It did not repeat the individual comparisons or verify the original WebP packages. New captures are external to Git in the visualization directory ending in 3ebda9492c2e.

| Historical baseline | Changed surface | Current authenticated browser evidence |
| --- | --- | --- |
| V1 shell, V2 controls, V5 inventory | Compact top bar, scoped navigation, shared controls | Four role contexts, campus list and timezone, floor inventory, bed detail and drawer |
| V1 student directory, V4 People | Continuous institutional relationships, reconciliation, import and commitment context | Student list and detail, annual comparison form, building decisions and history, campus list/create/transfer/end, import history |
| V7 discovery and V6 ticket patterns | Exact choices, consent, classified periods and reservation status | Selected room with one solo and two group bed controls, native solo submission, student list and drawer, staff queue, period list, student and staff details, approved student detail |
| V6 allocation | One entry, roster, method, recommendation and mapping review | Scoped staff roster and all three native method previews, manager allocation list |
| V6 transfers and V8 lifecycle | Arrival validation and coordinated movement | Reservation, check-in form, occupied source, cross-campus decision, reserved destination, complete and cancel forms |

## Corrections

Annual review used paragraph rendering outside the shared field grid. The two record IDs lacked standard widget classes. Building decisions used the field wrappers but omitted native widget classes and the shared footer. Both now use StyledFormMixin, shared field and error rendering, section spacing, compact heading levels and the responsive action row. No shared CSS, JavaScript, permissions, validation rules, database schema or service behavior changed.

## Browser and accessibility

Chromium headless with fictional Django sessions on loopback PostgreSQL. The harness used the local Bootstrap stylesheet. External icons and Bootstrap JavaScript were blocked, so icon fidelity and Bootstrap-dependent interactions remain unverified. Captures at 1280 and 320 accompany document width measurements at 1440, 1280, 768, 390 and 320. One supplementary placement capture showed 14 px overflow with missing workspace styling. The repeat served repository static files directly and required base, components and workspace stylesheets. Placement then fit at all widths.

Automated keyboard replay measured #eef2f6 on the active select and timezone options, a separate select outline, Escape and Tab to the source ID. Both record drawers reached the right edge and restored trigger focus on Escape. At 390 with scripting disabled the comparison and placement forms retained one and three visible native selects respectively and returned field errors on incomplete submissions. The native solo booking reached booking details. A separate manager test-client approval produced one reservation. Service fixtures established the cross-campus proposal and destination reservation. The comparison showed Checked in at source and Reserved at destination with authorization deferred to physical confirmation.

Reduced motion was requested in Chromium. Checkmark generation and bottom-right feedback positioning were inspected in source. Visual sampling and scripted keyboard checks do not establish full contrast, keyboard or assistive technology coverage. No manual keyboard session, accessibility scanner or screen reader was used.

## Regression and decision

Temporary external settings used IPv6 loopback, a dedicated preview database and separate Django test databases with MD5 hashing only for verification. Database identity was checked before preview writes. No configured application or rehearsal database was used. Django check, migration drift dry run and Git whitespace check passed. History review and building placement passed 18 focused tests. The single full PostgreSQL run with three workers passed 1,400 tests in 182.037 seconds. Django removed the test databases. The original V10 report and four pre-existing untracked files were preserved.

Recommend owner review for integration within this focused scope. Remaining browser coverage includes populated import updates, historical pair confirmation, commitment conflicts, group consent transitions, rejection, withdrawal, legacy reconciliation, proposal finalization, arrival boundary errors, checkout and final physical movement. These were not certified by the page captures. The regression suite provides separate server-side coverage. No merge or production readiness work is included.

The final stylesheet-checked replay returned HTTP 200 and zero page-level horizontal overflow for every sampled state at all five widths.
