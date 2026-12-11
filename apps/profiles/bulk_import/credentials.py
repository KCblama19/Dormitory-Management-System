"""Encrypt temporary passwords and deliver only current, claimable credentials."""

import json
from datetime import timedelta

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.debug import sensitive_variables

from apps.accounts.models import User
from apps.core.exceptions import ConflictError, ValidationError
from apps.profiles.bulk_import.batch_service import ImportBatchService
from apps.profiles.bulk_import.models import (
    ImportBatch, ImportBatchRow, ImportCredential, ImportCredentialDownload,
)
from apps.profiles.bulk_import.updates import _require_admin
from apps.profiles.models import Staff, Student
from apps.profiles.provisioning.credential_service import CredentialReissueService


class CredentialKeyError(RuntimeError):
    """The deployment must supply the import credential encryption key."""


@sensitive_variables()
def credential_cipher():
    try:
        return Fernet(settings.PROFILE_IMPORT_CREDENTIAL_KEY)
    except (TypeError, ValueError) as exc:
        raise CredentialKeyError("Configure a valid PROFILE_IMPORT_CREDENTIAL_KEY.") from exc


def _credential_version(account):
    return salted_hmac(
        "profiles.bulk-import.issued-credential", account.password, algorithm="sha256",
    ).hexdigest()


def _binding(row, account, identifier):
    return [
        str(row.batch_id), str(row.pk), str(account.pk), identifier,
        _credential_version(account),
    ]


def available_credential_count(batch):
    envelopes = _unexpired_envelopes(batch).select_related("account", "row__student", "row__staff")
    count = 0
    for envelope in envelopes.iterator(chunk_size=250):
        profile = envelope.row.student or envelope.row.staff
        if (
            profile is not None
            and not CredentialReissueService.get_reissue_blocker(
                profile=profile, account=envelope.account,
            )
            and constant_time_compare(
                envelope.credential_version, _credential_version(envelope.account),
            )
        ):
            count += 1
    return count


@sensitive_variables()
def persist_credential(cipher, row, profile, password):
    account = profile.user
    payload = [_binding(row, account, row.institutional_id), password]
    try:
        ImportCredential.objects.create(
            row=row,
            account=account,
            credential_version=_credential_version(account),
            ciphertext=cipher.encrypt(json.dumps(payload).encode()),
            expires_at=timezone.now() + timedelta(hours=settings.PROFILE_IMPORT_DELIVERY_TTL_HOURS),
        )
    except IntegrityError as exc:
        raise RuntimeError("The credential envelope could not be saved.") from exc


def _unexpired_envelopes(batch):
    return ImportCredential.objects.filter(
        row__batch=batch,
        row__status=ImportBatchRow.Status.CREATED,
        expires_at__gt=timezone.now(),
    )


@sensitive_variables()
@transaction.atomic
def deliver_credentials(*, actor, batch_id, password):
    actor = _require_admin(actor, lock=True)
    batch = ImportBatchService._lock_owned_batch(actor=actor, batch_id=batch_id)
    if not password or not check_password(password, actor.password):
        raise ValidationError("Enter your current administrator password.")

    cipher = credential_cipher()
    envelopes = (
        _unexpired_envelopes(batch)
        .select_related("row")
        .order_by("row__row_number")
    )
    model = Student if batch.kind == ImportBatch.Kind.STUDENTS else Staff
    receipt = []
    for envelope in envelopes:
        row = envelope.row
        profile_id = row.student_id if model is Student else row.staff_id
        try:
            profile = model.objects.select_for_update().get(pk=profile_id)
            account = User.objects.select_for_update().get(pk=envelope.account_id)
        except (model.DoesNotExist, User.DoesNotExist):
            continue

        identifier = profile.student_id if model is Student else profile.staff_id
        if CredentialReissueService.get_reissue_blocker(profile=profile, account=account):
            continue
        if (
            envelope.expires_at <= timezone.now()
            or not constant_time_compare(envelope.credential_version, _credential_version(account))
        ):
            continue

        try:
            binding, secret = json.loads(cipher.decrypt(bytes(envelope.ciphertext)))
        except (InvalidToken, ValueError) as exc:
            raise ConflictError("An import credential could not be decrypted. Contact the operator.") from exc

        if binding != _binding(row, account, identifier):
            raise ConflictError("The stored credential does not match its import row.")

        receipt.append((identifier, secret))

    if receipt:
        ImportCredentialDownload.objects.create(batch=batch, actor=actor, count=len(receipt))
    return receipt
