# UAT-D11.5 operational reports and exports

Baseline `a8e9b1f` on `feature/production-readiness`, following D11.4 and its 1,528-test PostgreSQL regression. The attachment directory contained the written milestone. The Reports reference screenshot was unavailable, so the workspace follows the written requirements and the existing CampusDorm shell and frontend standard.

## Existing implementation and reuse

- The operations dashboard and inventory screens already derived bed state from real bed positions, operational hierarchy, active assignments and unreleased booking holds. Reports reuse `bed_inventory` and the same occupancy and commitment aggregates as the dashboard. The workspace adds full campus or building breakdowns, including buildings with zero capacity.
- Assignment work queues already defined campus-local expected arrivals and overdue reservations. Reports share the deadline expressions and reuse assignment visibility and source/destination transfer scoping. The lifecycle remains read-only.
- The booking queue, allocation directory and import history already expose scoped source records and detail views. The workspace links to those authorized views. Import CSV already provided spreadsheet cell protection, which general report exports reuse. No reporting table or migration was added.

## Reports and date rules

| Report | Record and scope | Applied date range |
| --- | --- | --- |
| Occupancy and capacity | Current physical inventory grouped by campus or building. Summary totals cover the same selection across all pages. | Current snapshot |
| Student accommodation | One institutional student. Shows effective campus and designation, institutional housing eligibility, and the current reserved or checked-in assignment with its schedule. Location filters match effective placement or current housing. | Current snapshot |
| Booking activity | One individual or group booking. Affected students comes from its stored participants or the legacy applicant fallback. Status and closure timestamps come from the booking. Recorded student cancellation context comes from the transaction-bound audit event, where present. | Submission timestamp in the booking campus |
| Administrative allocation | One administrative request. Method and approval status come from the request. The member count and the number of members with a recorded assignment distinguish a saved proposal from a reservation outcome. The assignment count includes later cancellations, expiry and completed stays. | Creation timestamp in the allocation campus |
| Arrivals and departures | One assignment with its matching events. Pending ordinary arrivals include the grace period. Overdue starts the local day after the check-in deadline while the reservation still exists. Expected departure is the current schedule for checked-in residents. Physical check-in and checkout come from their recorded timestamps and include moves. | Expected arrival, check-in deadline, actual check-in, expected checkout or actual checkout, according to the matching event |
| Transfers | One transfer request per student. Group and bulk requests have a shared batch reference. Source and destination come from the requested beds, and authorization and physical completion are separate. | Creation timestamp in the source campus |
| Bulk imports | One batch with operation, actor and recorded counters. Successful means created plus updated. The existing detail view retains its own access and artifact controls. | Creation timestamp in the configured application timezone |

Calendar filters are inclusive at both ends. Each campus is evaluated in its own timezone in a cross-campus report. Date fields such as expected arrival are compared directly. Timestamps show the compact UTC offset at the recorded instant. Historical report rows show the current workflow outcome alongside its recorded dates.

The physical denominator counts every non-retired bed, including maintenance or out-of-service inventory. Occupancy counts checked-in assignments by bed. A zero denominator displays N/A. Operational capacity counts available beds with active, unrestricted hierarchy and positions within the configured room capacity. Reserved and occupied come from assignment states. A hold commits capacity until its recorded closure. Uncommitted availability requires an operational position with no checked-in or reserved assignment and no open hold. Unavailable means non-retired and non-operational. Commitments and inventory condition are independent facts, so the columns can overlap. The report keeps retired positions visible as a separate count.

Student placement follows the domain selectors for effective, start-inclusive and end-exclusive institutional records. Housing follows active assignment state even when placement changes. The eligibility column reports the stored institutional status. Each operation still has its own authorization, placement, date, compatibility, availability and commitment rules.

## Authorization

| Audience | Available report scope |
| --- | --- |
| Active global administrator | All seven reports across authorized system records |
| Active building manager or staff | Inventory, bookings, administrative allocation, arrivals and departures, and transfers within their assigned building. Both transfer endpoints must be in that building. |
| Student, inactive or unassigned operator | No administrative reports |

The student directory and import batches retain the source policies' global-admin boundary. Building-wide student placement reporting would need an explicit institutional privacy decision. Filter choices, details, query rows and output routes share the report's scope. Invalid filters produce an error and yield no data. The filters work as native GET controls, and the existing dependent selector resets building when campus changes. Scope and compatible dates are retained when switching categories. Category-specific filters are retained on pagination and output links.

## Output

CSV streams the complete matched queryset in deterministic order with translated headings, UTF-8 BOM, standard CSV quoting and the existing formula guard. Institutional identifiers are serialized as text values in the raw CSV. Use the spreadsheet's text-column import option to preserve leading zeroes when it would otherwise auto-convert them. The general export omits contact data, identity verification fields, credentials, upload files, import payloads and free-form decision notes.

Print view shows applied filters, reporting scope, an offset-bearing generation timestamp and up to 500 matched rows. Larger requests receive an explicit limit message with a complete CSV link. The print stylesheet hides controls and allows the table to expand for browser Print or Save as PDF. A direct print of the workspace identifies the displayed page.

## Verification

### Automated and browser checks

The 23 focused PostgreSQL and dashboard tests passed in 29.705 seconds. They exercise all seven reports and compare open holds with direct SQL and the dashboard. Coverage includes zero capacity, retired and unavailable beds, reservations versus occupancy, cross-campus calendar boundaries, active and historical activity, filter validation, forged HTML/CSV/print scope, pagination, Unicode, spreadsheet formula protection and sensitive-field exclusion. Django system checks and migration drift checks passed. JavaScript syntax checks passed for all 17 existing scripts.

The final full PostgreSQL regression passed all 1,537 tests in 353.924 seconds, including the existing migration rollback coverage. The isolated PostgreSQL 18 cluster used three workers, ordinary planner settings, test-only MD5 hashing and fsync disabled. Verification used disposable databases. Git whitespace checks passed.

Authenticated headless Chrome exercised the reports at 1440, 768 and 390 pixels. The replay checked category navigation with retained filters, the campus-dependent building reset, lack of page-wide overflow, native filter form submission with script execution disabled, an empty result, a complete CSV response and browser PDF rendering with visible scope and hidden controls. It exercised administrator, building manager, building staff and student sessions using fictional profiles.

### Performance

| Disposable synthetic fixture | Observed result |
| --- | --- |
| 1,000 bookings, filtered page 2 | 25 records, 11 SQL queries, 0.214 s end to end |
| Same booking filters, CSV | All 1,000 records, 5 SQL queries, 0.810 s including consumption |
| 4,802 physical beds, 26 buildings, 2 campuses | Inventory page and totals in 10 SQL queries, 3.775 s on the first Django request |
| Same inventory, CSV | All 26 buildings, 3 SQL queries, 0.504 s including consumption |
| PostgreSQL `EXPLAIN ANALYZE`, 4,802-bed fixture | Execution took 442 ms for the first 25 buildings and 273 ms for the campus breakdown. The earlier correlated hierarchy check took 1,086 ms and 880 ms respectively. |

The measurements are local observations under concurrent verification activity. Django retrieves 25 details per page plus the matching count, and export iterates in chunks of 500. Inventory totals aggregate annotated bed rows, and each displayed campus or building gets one breakdown aggregate. Operational capacity uses the shared hierarchy condition directly on those rows. Inventory retains independent commitment and condition facts without multiplying bed counts by historical joins.

The PostgreSQL plan review covered the existing booking room, participant and audit indexes, and the bed, room, floor, building and commitment relationship indexes. Searches and cross-campus calendar predicates can still require filtering matching activity rows. No index or planner setting was changed for reporting.

## Remaining limits and deferred work

- Occupancy history would require reconstructible inventory and commitment snapshots. The workspace reports current inventory only.
- Group consent invitations that have yet to produce a transfer request remain in the consent workflow. Historical booking cancellations without an applicable ledger event retain their stored status without inferring a withdrawal. Physical overdue departure has no corresponding assignment rule and is omitted.
- Date predicates localize timestamps per record. Further indexing decisions need production-equivalent workload evidence. Each export is a fresh read, so concurrent operational changes can appear between browsing and submitting an export.
- Reception and bulk lifecycle actions, student discovery, Chinese localization and shell redesign remain outside this checkpoint.
