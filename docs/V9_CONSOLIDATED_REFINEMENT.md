# Visual Transformation V9

V9 started from `6242bed97725dc59719a5b8d92ba8b074188eeed` on `feature/frontend-rebuild`. The working frontend design guide in this checkout is [FRONTEND_DESIGN.md](FRONTEND_DESIGN.md). The original reference index, visual register and deferred-work register were reviewed alongside the existing component documents. The 46 unique reference images were reviewed as contact sheets, with the primary bed inspection reference checked at full size. The owner’s final placement instruction applies to both record drawers and floating alerts, which all open or appear on the right.

## Visual closure

| ID | Change and evidence | Status |
| --- | --- | --- |
| VIS-01 | Floor map tiles open the right-side bed inspector. The canonical link returns the full bed page. The scoped fragment has private cache and variant headers, and exposes no occupant names. Django tests cover administrator, scoped staff, foreign bed denial, student denial and an open hold. Browser evidence covers keyboard, touch-sized viewports and native fallback. | Implemented, owner review pending |
| VIS-02 | Room inventory is first on floor detail. Compact position tiles use glyphs, semantic color and a text legend. The map retains real counts, retired positions and its room-table alternative. Existing fixed-query pagination regression remains in the suite. | Implemented, owner review pending |
| VIS-03 | Student and staff issuance/reissue use the separate protected receipt. Existing bulk re-authentication and download carry the shared warning treatment. Actual Chromium provisioning captured masked passwords and redacted IDs. The existing booking ticket remains available and uses the right edge per latest owner direction. | Implemented, owner review pending |
| VIS-04 | Accommodation filters, hierarchy forms, staff and import defaults use contextual building labels. The duplicate-building regression asserts unique choices and exact IDs through floor, room and bed results. Chromium selected the Harbor Campus result by keyboard and submitted the native ID. | Implemented, owner review pending |
| VIS-05 | Floor, room and bed tables show the entity heading and parent context. Related records use canonical links. The room and bed directory captures show the contextual parent filters and rows. | Implemented, owner review pending |
| VIS-06 | Accommodation campus filters use short names and resolve same-name campuses by university code. Specified blank labels and field-specific search placeholders appear in native and enhanced modes. Academic placement create/transfer preserve timezone, campus code and university in choices to retain their date-sensitive context. | Implemented with a placement exception, owner review pending |
| VIS-07 | Shared styled listbox adopted across ordinary labeled workspace single-selects, including inserted modal and formset controls. Actual Chromium open controls cover accommodation filters, the provisioning form, a dynamically populated campus modal, the separate timezone picker and native fallback. The allocation replay added a row, checked focus and unique IDs and opened its bed picker. The browser uploaded a CSV and opened a mapping picker. Screen-reader output remains open. | Implemented, partial interaction verification |
| VIS-08 | Targeted changes align toolbar density, table headings and numeric alignment, popup states, control and text contrast, room layout, receipt hierarchy, favicon and feedback placement. The original reference set informed the changes. V10 remains the full historical page-by-page comparison. | Targeted corrections implemented, final comparison open |

## Verification and evidence

The V8 baseline and V9 Chromium previews used separate local PostgreSQL databases, fictional records and the pinned Bootstrap and Icons assets from a local test mirror. The preview script, baseline archive, reference contact sheets and screenshots are external to Git. See `V9_SCREENSHOT_INDEX.md` in the local V9 evidence directory for the exact file mapping.

- Executed widths include 1440, 1280, 390 and 320 CSS pixels. Actual Chromium tab zoom was set to 200%, with a 720 CSS pixel effective width. The filter and inspector were opened at zoom.
- Checked booking and bed fragment routing, the floor map, contextual filter application, modal option updates and timezone lookup, password visibility, the import rail and its CSV mapping form. The JavaScript-disabled browser used the canonical bed URL and applied the native building filter.
- Keyboard checks use arrow navigation, Enter, Escape, focus return and drawer Tab wrap. Capture-only dashboard checks exercise the four roles at 390 CSS pixels. The protected receipt evidence masks the password and redacts the synthetic institutional ID.
- Token-pair checks measured ordinary main and muted text, semantic status foreground/background and input boundary contrast. Muted text measured 5.54:1 on white and 5.21:1 on pale slate. Semantic text pairs measured at least 5.30:1. The shared input boundary measured 3.56:1 on white and 3.34:1 on pale slate. Full application-wide contrast, reduced-motion and assistive-technology replay remain to be completed.
- Focused PostgreSQL verification passed 14 tests for the corrected import receipt and the new bed fragment and contextual-filter tests. An earlier 1,333-test run surfaced two academic placement label regressions. The established timezone-sensitive choice labels were restored.
- Django system check, migration dry run, JavaScript syntax checks and Git whitespace checks passed. Django found the local favicon through the static files finder. The final serial PostgreSQL run passed **1,333 tests** in 539.900 seconds (exit 0). It ran with the repository virtual environment using `python manage.py test --parallel 1 --noinput` against a fresh isolated test DB.

## Deferred work register

The owner-supplied master register retains the original requirements and historical context. These dispositions are specific to V9.

| ID | V9 disposition |
| --- | --- |
| D01 | Targeted inventory, open selectors, filters and shared receipt styling implemented. Historical visual review remains V10. |
| D02 | Open for V10 independent comparison against the complete V1 reference set. |
| D03 | Open for cross-browser replay. Chromium verifies open and native controls on representative workspace routes. |
| D04 | Django found the local shared favicon, and the base template links to it. |
| D05 | Translation and language switching await a separate scope decision. |
| D06 | Persistent notifications await a separate scope decision. |
| D07 | Audit UI and comprehensive audit trail remain for Phase 13 scope and security review. |
| D08 | System configuration UI awaits a separate scope decision. |
| D09 | Floor inventory implemented. Prototype-only physical geometry, scheduling and reports remain outside the milestone. |
| D10 | Availability parity across selectors, dashboards and directories remains for Phase 13. |
| D11 | End-to-end manual CSV/XLSX import replay remains for Phase 13. |
| D12 | Owner-led end-to-end demonstration remains pending. |
| D13 | Booking deadline scheduling awaits production setup. |
| D14 | Assignment deadline scheduling awaits production setup. |
| D15 | Import processing and cleanup scheduling await production setup. |
| D16 | Authentication and claim rate limiting remain for Phase 13. |
| D17 | Temporary credential expiry remains a policy decision. |
| D18 | Claimed-account recovery awaits a separate scope decision. |
| D19 | Individual credential issuance audit remains for Phase 13. |
| D20 | Inconsistent legacy account state reconciliation remains for Phase 13. |
| D21 | Session invalidation across restriction and restoration remains for Phase 13. |
| D22 | In-flight administrator revocation and locking review remains for Phase 13. |
| D23 | Cross-module authorization and locking audit remains for Phase 13. |
| D24 | Cross-role institutional ID database guarantee remains for Phase 13. |
| D25 | Cross-identifier collisions remain for Phase 13 security review. |
| D26 | Legacy import dry-run locking review remains for Phase 13. |
| D27 | Individual and bulk receipt behavior covered by existing tests. Production HTTPS, logging, CSP, TTL, re-authentication and encryption-key review remain for Phase 13. |
| D28 | Browser replay used a test mirror for pinned assets. Offline production serving remains open. |
| D29 | Cross-role end-to-end acceptance and denial replay remain for Phase 13. |
| D30 | Production deployment, recovery, observation and operating procedures remain for Phase 13. |
| D31 | Role pages without direct references retain the established workspace design. Visual acceptance remains V10. |
| D32 | V7 used the student discovery reference. Final comparison remains V10. |
| D33 | Representative keyboard, 200% reflow and narrow viewport checks performed. Broader role, browser and assistive-technology acceptance remains open. |
| D34 | Independent review of all earlier dashboard renders remains V10. |
| D35 | Standalone Accounts directory awaits a separate scope decision. |
| D36 | The V4 booking reference was carried into V7. Final comparison remains V10. |
| D37 | Individual native and 200% checks cover V9 inventory and filters. Full historical V4 route replay remains open. |
| D38 | Dedicated screen-reader runs remain open. Chromium accessibility roles and keyboard behavior do not establish announcements. |
| D39 | V4 earlier captures still need independent V10 comparison. |
| D40 | Scoped inventory, commitment visibility, pagination and privacy checks performed. Cross-role inventory parity remains in D10. |
| D41 | Browser verified campus modal insertion, country-driven region reload and separate timezone search. Full building dual-submit browser replay remains open. |
| D42 | Local PostgreSQL runs used isolated serial execution. Production recovery characterization remains Phase 13. |
| D43 | Actual 200% coverage includes V9 open controls. Dedicated spoken-output verification remains open. |
| D44 | Test environment disk capacity remains a Phase 13 concern from V6. |
| D45 | Booking remains room-level and allocation services select beds. V9’s inspector is read-only. |
| D46 | V7 independent visual and screen-reader review remain open. V9 checked the preserved booking ticket flow. |
| D47 | V8 derived pages retain the existing compositions and inherited references. V10 comparison remains open. |
| D48 | General browser zoom and native fallback have representative V9 coverage. Screen-reader and remaining role/workflow replay stay open. |

## Manual acceptance

1. In Chromium at 1440 and 390 pixels, open a floor with multiple rooms. Switch between inventory and table. Tab to a bed, press Enter, confirm the right drawer, Tab and Shift+Tab through its controls, then press Escape. Verify focus returns to the same tile. Open a booking ticket and confirm the same right-side placement. Complete an authorized save and confirm the dismissible alert appears at bottom right.
2. In Floors, open the Building picker, search one campus and select the identically named building with its context visible. Apply and verify the canonical record, then reset. Repeat with JavaScript disabled using the native control. At 200% browser zoom and 320 CSS pixels, open the same filters and drawers. Check focus visibility, table scrolling within its region and access to the close and primary actions.
3. In Campus creation, select a country with listed regions, open the refreshed region list and open the timezone picker. Search a city, IANA zone and fractional offset. Run the University optional timezone case and both Building save buttons. In manual allocation, add a row, check the generated field labels and select a bed. In Imports, step through the six-stage rail and open a mapping menu.
4. With synthetic data, provision an account. Check the receipt shows the holder, active/unclaimed status and activation steps. Verify Show, Hide, Copy and reissue rules. Keep the secret out of captures and logs. With scripts disabled, verify authorized delivery directly on the receipt without taking a screenshot.
5. On Windows with Narrator or NVDA and Chromium, repeat the drawer, modal and select checks. Listen for role, expanded and selected states, the drawer title, usable focus order and return, field and summary validation, operation announcements, and the current import stage. Perform this as a spoken-output session. V9 did not capture spoken output from a screen reader.

The acceptance target draws on [WCAG 2.2](https://www.w3.org/TR/WCAG22/), the [ARIA combobox pattern](https://www.w3.org/WAI/ARIA/apg/patterns/combobox/) and the [ARIA modal dialog pattern](https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/).
