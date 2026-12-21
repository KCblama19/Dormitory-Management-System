# CampusDorm

CampusDorm is a university housing management system developed as an undergraduate engineering project. It coordinates institutional student and staff records, housing eligibility, bed inventory and the different decisions involved in reserving and occupying university accommodation.

The application supports multi-campus institutions with scoped housing operations, exact-bed booking, administrative allocation and an auditable housing lifecycle.

## Capabilities

- Institution-provisioned accounts and identity claiming.
- University, campus, building, floor, room and bed inventory, including reusable bed configurations.
- Student admission, optional academic records, continuous campus placement and building authorization.
- Individual and roommate-group bookings with explicit bed selection, consent, holds and approval.
- Automatic, Recommended and Manual administrative allocation.
- Reservations, reception, check-in, checkout, extensions, cancellation, transfers and eligibility review.
- CSV and Excel roster import with preview, confirmation, background execution and protected credential delivery.
- Role-specific dashboards, notifications, audit records, operational reports and exports.

## Institutional roles

| Role | Scope and responsibilities |
| --- | --- |
| Global administrator | Institution-wide configuration, identity provisioning, campus/building authorization and authorized housing decisions. |
| Building manager | Operational decisions and approval of human-selected allocations within assigned building scope. |
| Building staff | Authorized building operations, automatic allocation and preparation of human-selected proposals. |
| Student | Own housing discovery, bookings, roommate participation and permitted lifecycle requests. |

Accounts must be active and appropriately claimed. Domain policies enforce role and object scope independently of Django's administrative flag.

## Architecture and engineering

CampusDorm is a modular, server-rendered Django monolith.

~~~mermaid
flowchart TD
    Browser --> Views
    Views --> Forms
    Views --> Policies
    Views --> Selectors
    Views --> Services
    Services --> Policies
    Services --> ORM
    Selectors --> ORM
    ORM --> PostgreSQL[(PostgreSQL)]
    Views --> Templates
    Templates --> Browser
    Worker[Import worker and scheduled commands] --> Services
~~~

The physical hierarchy is University → Campus → Building → Floor → Room → Bed. Institutional identifiers belong to student and staff profiles. Academic references, campus placement, building authorization and physical housing commitments have independent lifecycles.

PostgreSQL transactions, row locks, advisory locks and database constraints protect competing booking, transfer, allocation and import operations. Services revalidate authority and bed availability at the decision boundary. A booking approval consumes exact holds and creates reservations atomically. Physical arrival is a separate operation.

| Layer | Technology |
| --- | --- |
| Backend | Python, Django 5.2 |
| Database | PostgreSQL, Psycopg 3 |
| UI | Django templates, HTML5, CSS, Bootstrap 5.3, Bootstrap Icons, vanilla JavaScript |
| Imports and security | openpyxl, defusedxml, cryptography |
| Testing | Django test framework, unittest |
| Deployment package | Gunicorn, Nginx, systemd |

See the [current system architecture](docs/SYSTEM_ARCHITECTURE.md) for module boundaries, data model, authorization and transaction design.

## Getting started

Install Python 3.10 or later, Git and PostgreSQL. Clone the repository and create an isolated Python environment:

~~~bash
python -m venv venv
# Linux/macOS
source venv/bin/activate
# Windows PowerShell: .\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
~~~

Create a dedicated local PostgreSQL database and login role, using a unique name and password:

~~~sql
CREATE ROLE campusdorm_dev LOGIN PASSWORD 'replace-with-your-local-password';
CREATE DATABASE campusdorm_demo OWNER campusdorm_dev;
~~~

Copy [.env.example](.env.example) to .env. Configure the database name, user, password, loopback host and port to match your dedicated database. Set DJANGO_DEBUG and allowed hosts for local development. Generate independent application and import encryption keys:

~~~bash
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
~~~

Save those values as DJANGO_SECRET_KEY and PROFILE_IMPORT_CREDENTIAL_KEY respectively. Keep .env and actual credentials private.

~~~bash
python manage.py migrate
python manage.py check
python manage.py createsuperuser
python manage.py runserver 127.0.0.1:8000
~~~

Open [the local application](http://127.0.0.1:8000/). For fictional demonstration data instead of manually configuring the institution, follow the [demo provisioning guide](docs/DEMONSTRATION_DATA.md) on a fresh database. The [presentation walkthrough](docs/DEMONSTRATION_GUIDE.md) also provides a separate research-fixture path.

To process confirmed bulk imports, run this command in a separate terminal using the same environment:

~~~bash
python manage.py process_profile_imports --continuous
~~~

## Testing and research

The regression suite targets PostgreSQL. Create a dedicated isolated cluster as described in the [test setup](docs/DEMONSTRATION_DATA.md#isolated-test-cluster), then run:

~~~bash
python manage.py test --settings=config.isolated_test_settings --noinput
python manage.py check
python manage.py makemigrations --check --dry-run
~~~

The latest retained full regression evidence covers 1,562 tests, with 1,560 passing, one error and one failure. After a dashboard fixture correction, 32 focused tests passed. A subsequent clean full regression has not been verified. See the [verification reconciliation](docs/PUBLICATION_RECONCILIATION.md).

Historical research packages provide reproducible synthetic PostgreSQL measurements, executed query plans, concurrency experiments, injected worker failures and backup/restore observations. Results are associated with their original revisions and environments. They provide empirical evidence under controlled conditions, with explicit limitations.

- [Research evidence index](docs/research/CAMPUSDORM_RESEARCH_EVIDENCE_INDEX.md)
- [Performance benchmark scripts, raw data and figures](benchmarks/p13_3/README.md)
- [Operational reliability study](docs/research/CAMPUSDORM_OPERATIONAL_RELIABILITY_EVALUATION.md)
- [Recovery evaluation and reproduction](benchmarks/p13_5/README.md)

## Documentation and status

- [Documentation home](docs/README.md)
- [Operating and deployment instructions](docs/OPERATIONS_RUNBOOK.md)
- [Backup and recovery](docs/BACKUP_AND_RESTORE_RUNBOOK.md)
- [Release readiness and outstanding limitations](docs/RELEASE_READINESS_DECISION.md)

CampusDorm is intended for local demonstration, technical review and research reproduction. Institutional production readiness remains conditional on host-specific verification, operational and privacy policies, accessibility checks and the outstanding regression evidence. Representative application screenshots are pending selection and publication from a verified fictional demonstration.

## License

CampusDorm is released under the [MIT License](LICENSE). Vendored frontend dependencies retain their own license notices.
