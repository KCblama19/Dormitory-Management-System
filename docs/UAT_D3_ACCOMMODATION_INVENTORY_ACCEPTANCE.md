# UAT-D3 accommodation inventory

UAT-D3 extends the existing accommodation detail and inventory views from UAT-D2 checkpoint `a0eb98dd9369891884f5e3ac3350c3315a46c2cd`. Owner visual acceptance is pending.

Campus and building creation open the saved record. Campus detail offers Add building with its existing scoped parent prefilled. Building detail offers Add another building for the same campus and retains the existing setup action. The save-and-setup form action and room generation remain available. The workspace guards duplicate submits on the standalone forms and existing dialogs.

The Floors directory supports campus and building filters for global administrators. Building staff use their fixed building. The inventory link in Rooms and Beds opens the selected floor or directs the actor to the floor directory. Both Map and Table use the same floor-scoped, paginated rooms and matching beds. Floor links use actual floor records, preserve applicable filters and clear a room selection when moving to another floor.

The schematic groups beds by room position. Both views use the existing `bed_inventory()` and `bed_state()` behavior and the same bed controls. The map includes icons and a text legend. Table entries also display each state beside its position. All states remain inspectable through the existing authorized bed drawer and canonical detail route. The inventory reflects operational commitments and condition.

The inventory paginates at 25 rooms and prefetches the matching beds for that page. The room selector is limited to its floor. A forged room filter produces an empty result. A floor or bed outside the actor's scope is handled by the existing record lookup. The focused tests check query counts across room page sizes, filtered map/table parity and scoped reads without writes.

## Changed files

- Routes, permissions through the existing scoped selectors, and inventory queries in `apps/accommodations/urls.py`, `apps/accommodations/views/base.py`, `apps/accommodations/views/building_setup.py` and `apps/accommodations/views/records.py`.
- Directory, detail and form rendering in `templates/accommodation/directory.html`, `templates/accommodation/detail.html` and `templates/accommodation/form.html`.
- Shared map, table and bed rendering in `templates/accommodation/floor_inventory.html`, `templates/accommodation/floor_inventory_table.html` and `templates/accommodation/inventory_beds.html`.
- Workspace submit handling and inventory styling in `static/js/workspace.js` and `static/css/components.css`.
- Regression coverage in `apps/accommodations/tests.py`.

## Verification

- PostgreSQL verification uses disposable loopback clusters, fictional records and a process-local MD5 password hasher for automated tests.
- The Chrome fixture has duplicate building names across campuses, multilingual campus text, nonconsecutive floor numbers, an empty floor, and all six bed states.
- All 59 focused PostgreSQL tests passed in 136.776 seconds. Coverage includes hierarchy and building setup, scoped inventory, booking and dashboard behavior, and concurrent room generation. Django system checks, migration drift and Git whitespace checks passed.
- Chrome verified map/table bed parity, floor navigation with filters, empty inventory, occupied bed inspection and same-building scope. The browser exercised campus and building creation, the parent-prefilled continuation and the existing building setup link. Native navigation worked with application JavaScript blocked.
- Captures are in `uat-d2-local/browser-d3-a8ccb5dd/screenshots` under the task visualization directory. The 17 screenshots include the map, table and drawer at 1440, 1024, 768, 390 and 320 CSS pixels, plus the campus and building continuation views. The map and table stayed within one CSS pixel of their viewport widths.
- This report is included in the local checkpoint `Complete UAT-D3 accommodation inventory`.
- The schema and dependency files remain unchanged. The historical account activation incident remains open.
