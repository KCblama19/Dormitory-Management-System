# V4 People and academic implementation

V4 started from `ff0f61ce9f840a04f60d58e7994d0ae63a365c53` on `feature/frontend-rebuild`. The revised private package supplies seven CampusDorm design references, the V7 booking reference, and the existing Django Upload preservation reference. The current Django forms, queries, policies and services determine the data and actions. The working design specification in this checkout is [FRONTEND_DESIGN.md](FRONTEND_DESIGN.md).

## Route coverage

| Route family | V4 treatment |
| --- | --- |
| `student-list`, `staff-list` | Real summary counts and filters, joined toolbar and table, linked names, institutional ID and email, status text, scoped edit actions, pagination, and filtered reset |
| `student-detail`, `student-self`, `staff-detail`, `staff-self` | Refined identity summary, beside-content section navigation, authorized management actions and read-only facts. Existing profile anchors and history pagination remain addressable |
| `student-create/update`, `staff-create/update` | Shared Bootstrap dialog on the directory or profile, native CSRF POST, bound error recovery, direct full-page form, and original provisioning outcome |
| Account status, claim and credentials | Profile account summaries and authorized account actions. Both provisioning views render the protected receipt through the same renderer. The Accounts URL inventory has no standalone workspace directory or invitation operation |
| Degree, department, major, program and academic year list/create/update | Shared table/toolbar and ordinary form modal with direct fallback. Status, deletion and current-year operations retain their routes and protections |
| Enrollment and campus placement list/detail | The joined toolbar and focusable table region use the shared directory style. Record summaries highlight the actual academic context and status with grouped facts underneath |
| Enrollment create/progress/update and status, campus create/transfer/arrival/end | Existing focused and lifecycle forms, revision fields, confirmation semantics and server-side validation |
| Bulk import history, configure, upload, map, detail and reports | Shared stage layout and existing six-step progress component. Real mapping, review, queue, results and owner-credential controls retain their route and state contracts |

## Design and implementation decisions

- V4-03, V4-05 and V4-07 guide directory typography, spacing, status hierarchy and the joined table surface. Staff shows the actual building and role. Student shows the existing campus and program context, admission and eligibility. Filtered empty screens keep the headers and provide Reset.
- V4-04 and V4-06 guide the two- and three-column form compositions. Read-only identity is available below ordinary edit fields. The original form validates identity and permissions. Dialog origins are limited to the appropriate directory or the edited profile, with the current query retained. Invalid requests reopen the bound form with the same filters or profile history context. A missing dialog or JavaScript leaves the ordinary route available.
- V4-01 and V4-02 guide account field hierarchy and dialog density. Existing administrative suspensions, restorations, claim state and credential reissue still live on eligible profiles. There is no standalone account directory in V4.
- The student and staff profile layouts use full pages with an identity summary, compact section links and existing account, academic, campus, responsibility and history components. Status and credential actions remain permission-gated. Staff self-service follows the existing identity-correction policy.
- V4-08 is reserved for V7. V4-09 is the current Django design and establishes the Upload composition.

## V4-09 comparison

At the comparable 1280 px viewport, V4-09 scales its left progress rail edge to about x96 and its right content edge to x340. The rendered Upload matches those start positions. The 220 px progress card retains the vertical Configure → Upload → Map → Review → Process → Results order, completed Configure check, active Upload marker and progress bar. The two right panels align from x340 to x1241. Roster templates remain above the native file input, and Continue and Restart configuration sit below both panels. The mobile capture retains the current stage and adds a visible progress bar above the stacked panels. The measured mobile document and viewport were both 390 px wide.

## Private browser evidence

Captured in the in-app Chromium browser using fictional records in a separate PostgreSQL database. The captures are stored outside Git. Credential receipts were verified by their outcome headings and excluded from the image set.

| Evidence | Files |
| --- | --- |
| Students | `v4-student-directory-1440.jpg`, `v4-student-directory-390.jpg`, `v4-student-filtered-empty-1440.jpg`, `v4-student-add-1440.jpg`, `v4-student-add-390.jpg`, `v4-student-edit-1440.jpg` |
| Staff | `v4-staff-directory-1280.jpg`, `v4-staff-directory-390.jpg`, `v4-staff-add-1440.jpg`, `v4-staff-edit-1280.jpg`, `v4-staff-validation-mobile.jpg` |
| Profiles | `v4-student-admin-profile-1440.jpg`, `v4-student-account-management-1440.jpg`, `v4-student-self-profile-1440.jpg`, `v4-student-self-profile-390.jpg`, `v4-student-self-edit-390.jpg`, `v4-staff-profile.jpg`, `v4-staff-profile-mobile.jpg`, `v4-staff-self-profile-390.jpg` |
| Academics | `v4-academic-programs-1440.jpg`, `v4-academic-program-add-1440.jpg`, `v4-enrollment-detail-1440.jpg`, `v4-enrollment-edit-1440.jpg`, `v4-campus-placement-detail-1440.jpg`, `v4-campus-arrival-1440.jpg` |
| Bulk import | `v4-import-configure.jpg`, `v4-import-upload-desktop.jpg`, `v4-import-upload-mobile.jpg`, `v4-import-map-1280.jpg`, `v4-import-review-1280.jpg`, `v4-import-process-1280.jpg`, `v4-import-results-1280.jpg`, `v4-import-results-390.jpg` |
| Shared and prior milestone | `v4-university-shared-dialog-1280.jpg`, `v4-student-v3-dashboard-regression-1440.jpg` |
| Reference comparisons | `v4-import-v4-09-comparison.png`, `v4-comparison-staff-directory.png`, `v4-comparison-staff-edit.png`, `v4-comparison-student-empty.png` |

## Verification and deferred work

- The browser exercised search, reset, student and staff provisioning through the credential receipt heading, successful staff editing, staff server rejection, profile anchors, and a student self-service biography update. The modal wraps Tab and Shift+Tab, returns focus on Escape, and focuses the bound field after a server rejection. The staff self profile exposes its existing read-only building responsibility.
- The browser verified all six import stages. A synthetic Django workflow submission prepared Map, a partial Review, a queued Process, and Results with one created row and one invalid row. The focused HTTP tests cover upload, processing, owner-only reports and reauthentication for credentials, including the CSV and Excel journeys. The mobile browser showed no document-level horizontal overflow on Upload or Results.
- The full serial PostgreSQL regression passed all 1,321 tests in 556.769 seconds. Focused PostgreSQL runs passed 454 people, catalog, account and import tests and 156 provisioning, profile and lifecycle tests. The final staff choice labels and import feedback changes also passed their 75-test and 12-test focused runs. Django system checks, migration dry run, JavaScript syntax and Git whitespace checks passed.
- A prior serial run identified outdated action-copy assertions and profile edit naming. The staff assertion now checks Add and its existing endpoint, and the student profile retains its established accessible Edit profile name.
- The earlier parallel regression and its overlapping focused run were interrupted when local PostgreSQL entered recovery. Successful verification uses serial runs and isolated database names.
- Browser coverage includes 1280 × 800 and 1440 × 900 desktop viewports and 390 × 844 mobile, expanded and collapsed sidebar, and keyboard interaction. The standalone route is covered by direct HTTP tests. Browser-level JavaScript disablement, 200% zoom and screen-reader testing remain unverified.
- The standalone Accounts directory remains a product-scope decision. The production worker and cleanup schedule, personal end-to-end acceptance, and the prior security and deployment register remain deferred. V5 and V7 are outside this checkpoint.
