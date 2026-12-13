# P13.1 security and production configuration

Audit date 2026-12-13. Branch `feature/production-readiness`. Starting commit `bba898677746ae97fdca1481e4b10415fb8ccae1`. The ending checkpoint is the local commit introducing this report, available via `git log -1 --diff-filter=A --format=%H -- docs/P13_1_SECURITY_CONFIGURATION_ACCEPTANCE.md` after acceptance.

Scope follows the integrated authority and lifecycle decisions. [Architecture inventory](ARCHITECTURE_ALIGNMENT_INVENTORY.md) · [Alignment verification](ACCOMMODATION_ALIGNMENT_VERIFICATION.md) · [Migration report](ACCOMMODATION_ALIGNMENT_MIGRATION.md) · [V10-R acceptance](V10_POST_ALIGNMENT_ACCEPTANCE.md)

## Threat model and inventory

Protect accounts, credentials, institutional IDs, dates of birth, rosters, academic and placement history, and the integrity of physical housing commitments. Relevant actors include unauthenticated visitors, students, scoped building staff and managers, global administrators, and operators with shell or database access. Trust boundaries include the browser to the web process, reverse proxy to Django, app to PostgreSQL and its secrets, uploaded files to parsers, administrator to export recipient, and browser to the static asset origin.

| Surface | Existing defenses and reviewed paths |
| --- | --- |
| Accounts | Public login and three-stage claim. User is reloaded by the backend for session restoration. Invalid credentials get generic feedback. Restriction details require the correct password. Claim uses short-lived session proof, key rotation, password-bound verification, DOB verification, and a locked final update. Logout is POST with CSRF. No public reset or logged-in password change route is registered in Accounts. Institutional staff handle recovery, and the reissue flow is for unclaimed accounts. |
| Profiles and provisioning | Student and staff records use policy-scoped selectors and service authorization. Student profile administration, campus/building decisions and staff role/scope transitions have separate authority. Django `is_staff` does not confer domain authority. Sensitive credential receipts are no-store and have a restrictive page policy. |
| Rosters and reports | Global administrator and creator ownership checks cover upload, draft, preview, commit and downloads. Execution and credential delivery lock and recheck authority. Upload handling bounds compressed size, uncompressed archive work, rows, columns and cell size. CSV and XLSX parsing use validated formats, defused XML and formula rejection. Batch downloads use attachment headers and private/no-store controls. Delivery requires password reauthentication, expires, and consumes Fernet credential envelopes tied to account state. |
| Accommodation and housing | University, campus and inventory views use AccommodationPolicy and building scoping. Booking selectors distinguish organizer/participant access from building review. Services keep exact mapping, consent, capacity, holds and reservations under domain transactions. Allocation uses centralized role and scope checks for initiation and selection confirmation. Assignment, check-in, extension, checkout, termination and transfer are explicit scoped transitions. Transfer rechecks actor and dated placement before physical movement. |
| HTTP and assets | CSRF middleware precedes normal mutations. Relevant operation forms use POST, with GET for display, and login validates destinations against the current host and HTTPS state. Templates use automatic escaping. The workspace dialog parses a same-origin server-rendered fragment and rejects redirects. No custom CORS middleware is configured. Bootstrap, its bundle and icon CSS are exact-version CDN dependencies. |
| Operations and database | Accounts provisioning and superuser creation, profile import/process/cleanup and template generation, placement and booking reconciliation, and housing deadline processing are operator commands. Restrict shell and scheduled-job execution to approved operators. `/admin/` restricts registered Users and housing records through domain policies, and housing records are read-only. Normal SQL uses the ORM. Reviewed raw lock statements use trusted identifiers and bound values. PostgreSQL transactions, constraints and historical reconciliation remain authoritative. |

## Risk register

| Severity | Status and evidence | Correction and verification |
| --- | --- | --- |
| High in an exposed deployment | Development mode could default to DEBUG, with no production HTTPS and secret policy. Detailed failure pages or HTTP transport could disclose submitted data and credentials. | Explicit production mode, environment-only secrets, validation, HTTPS redirects, secure cookies, headers and production diagnostics filtering. Validate settings and run Django deployment checks on fixture inputs. |
| Dependency severity varies | Django 5.2.13 was below multiple upstream security releases. OSV also reported cryptography advisories and the existing development install contained an affected sqlparse version. Library findings do not establish reachability in CampusDorm. | Pin fixed releases, verify installation, audit the clean resolved runtime and run PostgreSQL regressions. |
| Medium | Suspended/locked accounts were rejected while disabled, but restoration could make an earlier session valid again if its password hash was unchanged. | Add an account session version and advance it in the locked lifecycle transition. Regression covers suspension, restoration, rejection of the old session and successful fresh login. |
| Medium | Some write services reused cached actor and Staff relations. A demoted manager passed the old termination policy snapshot. | Re-read authority before the affected booking, allocation, assignment and placement policy checks. Transfer and check-in already re-read authority and now share the helper. Regression proves a stale manager cannot terminate occupancy and an authorized administrator can. A separate transaction race between an authority read and a concurrent policy change remains to be measured and serialized where required in P13.3. |
| Medium | The login and claim routes lacked explicit POST redaction. CLI import wrote institutional identifiers and validation details to stderr. | Mark credential requests sensitive, filter production POST values and traceback locals, and put detailed CLI validation output in the private report only. Verify filter and account/import regressions. |
| Medium | The page shell trusted the CDN bytes at pinned URLs without integrity metadata. | Added SRI and anonymous CORS for all three references using hashes computed from the fetched bytes. Related fonts remain external. |
| Low | Claim verification skipped password work for ineligible or unknown identifiers. CLI exports used a narrower formula guard than web export, and web headers bypassed it. | Equalize hash work on rejected claim eligibility. Share the Unicode-aware CSV guard across exports and cover web headers. Existing formula and claim tests cover the related flows. |
| Deployment gate | Login and claim attempts have no shared throttle. The five DOB failures limit one claim proof. Fresh credential verification can start a new proof. | Verify shared, bounded throttling at a trusted ingress, with recovery and monitoring. Avoid permanent account locks and per-process cache counters. |
| Deployment gate | CSP compatibility, TLS, credential-delivery policy, logging and restoration depend on operational decisions. | Complete the handoffs below and attach deployment evidence. |

## Production configuration

Set `DJANGO_ENVIRONMENT=production` in the service environment for web and management processes. Production skips the local `.env`, forces DEBUG off and rejects invalid required values. Use independent randomly generated Django and Fernet keys in managed secrets. Keep the Fernet key backed up privately for its live delivery window. Rotating it without a delivery plan invalidates outstanding envelopes. Django uses its normal password validators and hashers. Database-backed sessions work across workers. The default local cache is suitable only for non-security-critical use. Production email is disabled pending an approved transactional mail workflow.

```dotenv
DJANGO_ENVIRONMENT=production
DJANGO_SECRET_KEY=<generated-django-secret-key>
DJANGO_ALLOWED_HOSTS=<public-service-hostname>
DJANGO_CSRF_TRUSTED_ORIGINS=
DJANGO_TRUST_PROXY_HTTPS=false
DJANGO_HSTS_SECONDS=0
DJANGO_HSTS_INCLUDE_SUBDOMAINS=false
DJANGO_HSTS_PRELOAD=false
DB_NAME=<production-database>
DB_USER=<restricted-runtime-role>
DB_PASSWORD=<database-password>
DB_HOST=<database-certificate-hostname>
DB_PORT=5432
DB_SSLMODE=verify-full
DB_SSLROOTCERT=<path-to-trusted-postgresql-ca>
PROFILE_IMPORT_CREDENTIAL_KEY=<generated-fernet-key>
```

Set exact HTTPS CSRF origins only for an approved cross-origin request flow. With TLS termination at a proxy, enable forwarded HTTPS only when clients cannot reach Django directly and the proxy strips any inbound value and sets its own `X-Forwarded-Proto`. Keep forwarded host trust disabled. Validate host rejection and redirects through the real ingress. Start HSTS after HTTPS is verified and increase the duration according to the deployment plan. Confirm every subdomain before enabling includeSubDomains or preload. PostgreSQL requires verified TLS except for an explicitly selected literal loopback connection.

Collect static files into `STATIC_ROOT` with a deployment identity and serve them read-only through an approved host. Roster file content is private and must never be mapped to a public media root. Bound request bodies at ingress and protect temporary upload storage. Do not cache authenticated pages, credential receipts, imports or exports at a shared proxy. Preserve no-sniff, frame and referrer headers. Use minimal request logging and exclude POST data, headers carrying credentials, session cookies and sensitive query data. Restrict operational and audit log access.

The existing receipt CSP denies third-party scripts, framing and form submission, and allows local scripts and the pinned CDN styles/fonts. A sitewide policy needs report-only testing in supported browsers with the Bootstrap runtime, workspace dialogs, inline style attributes and form validation. P13.1 adds no global CSP. Deploy-time assets, ingress and observability remain P13.2/P13.4 work.

Use a separate non-owner runtime PostgreSQL role with CONNECT on the application database, USAGE on the application schema, required table SELECT/INSERT/UPDATE/DELETE, and USAGE on the sequences used for inserts. Set default privileges from the migration owner for future objects. Keep schema CREATE, object ownership, extension provisioning, database creation, superuser and replication rights outside the runtime role. A migration identity needs ownership or role membership to alter objects and the approved extension setup for `btree_gist`. Keep migration, test and runtime credentials separate. `accounts.0008` adds a default-zero session counter without changing historical account or housing state. Reverting it removes revocation history and can make a previously invalidated older session eligible again until session expiry or an explicit session purge. Establish rollback handling before deployment.

## Privacy and owner decisions

Approve how temporary credentials are delivered, how administrators recover a claimed account, who may retain or open roster and report copies, and the retention policy for import metadata and institutional audit evidence. Existing defaults are 30 minutes for upload drafts and 24 hours for previews, delivery and reports. Enforce cleanup operationally and verify physical deletion and backups under the eventual institutional policy. A downloaded file is outside application expiration controls. CLI output files use exclusive creation and owner-only POSIX mode. Windows requires a private directory ACL. The legacy interactive provisioning command emits its one-time credential receipt on the terminal, so run it outside recorded shells or automated logs.

Decide whether to end all pre-existing sessions at rollout if past account restrictions warrant a retroactive revocation. The additive counter preserves previously issued sessions until a new restriction or password change revokes them. Set ingress abuse limits with recovery and help-desk input before opening traffic.

## Verification evidence

- Production deployment check with staged HSTS produced only `security.W004`. HSTS stays off until HTTPS is verified at the chosen ingress. A separate representative one-year HSTS configuration with subdomains and preload enabled produced zero findings and zero silenced checks. These runs use fixture secrets and explicit production settings. They verify Django's configuration checks. Proxy reachability, certificates and header rewriting require deployment evidence.
- The stable focused run passed 96 tests in 49.220 seconds, including booking and transfer migration replay and Profiles rollback. The stable full PostgreSQL 18.6 run passed 1,407 tests in 180.160 seconds. Both used Django 5.2.20, the audited runtime packages, three workers, and MD5 hashing in external test settings only. The production-mode settings suite passed 5 tests with its normal configuration. Django system checks, migration drift and Git whitespace checks passed.
- An earlier parallel attempt lost the failure traceback, so the diagnostic replay added test-only `tblib`. That replay showed six existing campus-placement cases using unsaved actors and one staff test expecting a save without the new session version. The fixtures now use persisted actors and the staff assertion checks that the revocation counter is saved. The final focused and full runs both used the corrected fixtures.
- Verification used PostgreSQL on a separate loopback port and checked its role, database name and data directory before writes. Browser fixtures and Django test databases contained fictional records. Django removed its test databases and the disposable server was stopped. The configured application and rehearsal databases received no connections or writes during this work.
- Headless Chrome on the fixture database completed account claim, authenticated sign-in, rejection of an old session after suspension and restoration, and fresh sign-in. The browser saw three integrity attributes and executed the Bootstrap bundle with SRI enabled. The harness served the fetched CDN CSS and JavaScript bytes to Chrome because direct browser CDN requests timed out. External font delivery and cross-browser acceptance remain P13.2.
- Dependency audit on 2026-12-13 used `pip-audit 2.10.1` with OSV against a clean PyPI-resolved Windows CPython 3.10 runtime. The initial cryptography pin reported four unique advisory IDs (`PYSEC-2026-3552`, `PYSEC-2026-3553`, `PYSEC-2026-3554`, `GHSA-537c-gmf6-5ccf`). The pre-existing development `sqlparse 0.5.5` also had known advisories. The final Django 5.2.20, cryptography 51.0.1 and sqlparse 0.6.1 set resolved to 15 packages with zero known OSV findings and no skipped packages. Exact-version OSV npm queries returned no findings for Bootstrap 5.3.3, Bootstrap Icons 1.11.3 or Popper 2.11.8. All three CDN SRI hashes were measured from the published bytes. Advisory feeds only cover known and indexed issues. Repeat at deployment for the target platform, Python runtime, PostgreSQL and native libraries.

Sources for deployment and dependency assessment follow. [Django deployment checklist](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/) · [Django security releases](https://www.djangoproject.com/weblog/2026/dec/02/security-releases/) · [cryptography changelog](https://cryptography.io/en/stable/changelog/) · [OSV](https://osv.dev/)
