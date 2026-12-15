# UAT-S1 account activation integrity

Branch `feature/production-readiness`. Accepted baseline `1032c0bca615472e326d6ef59e3bfafe07e693e9`.

## Incident status

The owner reported a historical activation of a student account using a different staff account's temporary credential and birth date. The investigation did not reproduce the behavior with freshly issued fictional accounts, and the activation regression checks passed. The owner reports no subsequent recurrence. The earlier response, database state and password-manager behavior are unavailable as evidence, and the original root cause remains unconfirmed.

Disposition is historical and unconfirmed. Reopen the incident if the behavior becomes reproducible or new evidence emerges. Final production security acceptance remains part of Phase 13.

The real HTTP paths rejected crossed credentials in both directions. The student claim also rejected the other birth date after the correct first-stage credential. The automated tests compare the rejected accounts' claimed flags and stored password states in memory and report only the assertion outcome. The state was unchanged. Exact-profile resolution and ambiguity rejection, checked account and password state, session rotation, the 15-minute proof window, DOB verification, and the final locked mutation remain in place. The generator uses 24 CSPRNG bytes, providing 192 bits of randomness. Single issuance returns a credential for its associated profile. Bulk receipts bind the encrypted credential to its batch, row, identifier, account, and password version. Reissue replaces that version.

## Verification

- A new PostgreSQL 18 cluster on loopback was verified by data directory, port, role and database. Django used fictional fixtures and test-only MD5 hashing. The configured original, rehearsal and UAT databases received no connections.
- Django `check` and `makemigrations --check --dry-run` exited 0 against disposable PostgreSQL. No model or schema changes were needed. The baseline seven database-free tests and the additional bound-widget test passed.
- The initial focused run executed 181 tests and failed in three variants of the same pre-existing integrated roster fixture. It supplied the application calendar date to campus-local housing validation during the interval when the dates differed. The fixture now derives housing dates from the test campus and keeps academic dates on the application calendar. The final focused PostgreSQL run passed all 182 tests in 38.558 seconds, including the competing activation and reissue test.
- Fresh headless Chrome exercised the real three-step account claim, wrong ID and wrong birth-date submissions, sign-in and POST logout. Both crossed submissions failed at credentials and the correct student flow completed. The live password inputs and HTML value attributes were empty on fresh, invalid, and post-logout responses. No application local or session storage entries appeared on the checked auth pages.
- Server-side tests cover the saved session invalidation and receipt paths. A saved-password browser profile was unavailable for comparison. Browser password managers can populate fields even when the server supplies empty password inputs. [MDN autocomplete reference](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Attributes/autocomplete)

The terminal suite used `manage.py test --noinput` with `apps.accounts.tests`, `apps.core.tests.test_claim_presentation`, and the profiles modules `test_account_claim_views`, `test_identity_provisioning`, `test_staff_provisioning`, `test_student_provisioning`, `test_profile_import_integration`, `test_profile_import_hardening`, and `test_profile_import_workflow`. The disposable runner supplied Django settings and disabled dotenv loading. Git whitespace checks exited 0.

## Files

- `apps/accounts/tests/test_claim_security.py` exercises activation and reissue against the same prior credential in competing transactions.
- `apps/core/tests/test_claim_presentation.py` checks password markup and semantic autocomplete attributes.
- `apps/profiles/tests/test_identity_provisioning.py` exercises paired identities, restriction and ambiguity, session proof, rendered errors and logout replay.
- `apps/profiles/tests/test_profile_import_workflow.py` exercises paired bulk receipt binding and uses the correct date contract in the existing integrated roster fixture.

## Owner review

Repeat using two freshly provisioned fictional identities, first in a clean browser profile and then in a separate profile with a saved fictional credential. Compare the server-rendered empty field with the live field before submitting. Capture only the browser version, application SHA, which stage accepted or rejected the submission, and whether a claimed flag changed. Keep the original records and issuance evidence private. There is no basis for changing historical accounts from this run. The documented shared ingress throttling gate is still separate from the five-attempt DOB limit in a claim session.
