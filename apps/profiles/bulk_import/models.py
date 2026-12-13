
"""
Persistent records for institutional profile imports.

ImportBatch records the administrator's import operation.
ImportBatchRow records the validation and processing outcome of
each source spreadsheet row.

These records intentionally do not contain temporary passwords.
"""

import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import F, Q
from django.utils.translation import gettext_lazy as _


validate_sha256 = RegexValidator(
    regex=r"\A[a-f0-9]{64}\Z",
    message=_("Enter a valid lowercase SHA-256 checksum."),
)


class ImportBatch(models.Model):
    """Track one complete student or staff import operation."""

    class Kind(models.TextChoices):
        STUDENTS = "STUDENTS", _("Students")
        STAFF = "STAFF", _("Staff")

    class OperationMode(models.TextChoices):
        CREATE_ONLY = "CREATE_ONLY", _("Create new profiles")
        UPDATE_ONLY = "UPDATE_ONLY", _("Update existing profiles")
        CREATE_AND_UPDATE = (
            "CREATE_AND_UPDATE",
            _("Create and update profiles"),
        )
        
    class OnboardingPurpose(models.TextChoices):
        IDENTITY_ONLY = "IDENTITY_ONLY", _(
            "Register institutional identities"
        )

        ACCOMMODATION_READY = "ACCOMMODATION_READY", _(
            "Prepare students for accommodation"
        )
        
    class SourceFormat(models.TextChoices):
        CSV = "CSV", _("CSV")
        XLSX = "XLSX", _("Excel workbook")

    class Status(models.TextChoices):
        DRAFT = "DRAFT", _("Draft")
        VALIDATING = "VALIDATING", _("Validating")
        AWAITING_CONFIRMATION = (
            "AWAITING_CONFIRMATION",
            _("Awaiting confirmation"),
        )
        VALIDATION_FAILED = (
            "VALIDATION_FAILED",
            _("Validation failed"),
        )
        QUEUED = "QUEUED", _("Queued")
        PROCESSING = "PROCESSING", _("Processing")
        COMPLETED = "COMPLETED", _("Completed")
        COMPLETED_WITH_ERRORS = (
            "COMPLETED_WITH_ERRORS",
            _("Completed with errors"),
        )
        FAILED = "FAILED", _("Failed")
        CANCELLED = "CANCELLED", _("Cancelled")
        EXPIRED = "EXPIRED", _("Expired")

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_profile_import_batches",
        verbose_name=_("Created by"),
    )

    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="confirmed_profile_import_batches",
        null=True,
        blank=True,
        verbose_name=_("Confirmed by"),
    )

    kind = models.CharField(
        max_length=10,
        choices=Kind.choices,
    )

    operation_mode = models.CharField(
        max_length=20,
        choices=OperationMode.choices,
        default=OperationMode.CREATE_ONLY,
    )
    
    onboarding_purpose = models.CharField(
        max_length=24,
        choices=OnboardingPurpose.choices,
        default=OnboardingPurpose.IDENTITY_ONLY,
    )

    expected_check_in = models.DateField(
        null=True,
        blank=True,
        help_text=_(
            "Target check-in date used to evaluate "
            "student accommodation readiness."
        ),
    )
    
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.DRAFT,
        db_index=True,
    )

    # Source-file provenance. The original uploaded file is not
    # permanently retained by this model.
    source_filename = models.CharField(
        max_length=255,
        blank=True,
        default="",
    )
    source_sheet_name = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text=_("The selected worksheet for Excel imports."),
    )

    source_format = models.CharField(
        max_length=4,
        choices=SourceFormat.choices,
        blank=True,
        default="",
    )

    source_sha256 = models.CharField(
        max_length=64,
        blank=True,
        default="",
        validators=[validate_sha256],
    )

    source_size_bytes = models.PositiveBigIntegerField(
        null=True,
        blank=True,
    )

    # Canonical-field-to-source-column mapping and batch-wide
    # defaults are stored separately from individual row data.
    column_mapping = models.JSONField(
        default=dict,
        blank=True,
    )

    batch_defaults = models.JSONField(
        default=dict,
        blank=True,
    )

    # University scope and batch-local mappings are independent of creation defaults.
    reference_config = models.JSONField(default=dict, blank=True)

    # Version the import contract and the preview that the
    # administrator explicitly approves.
    schema_version = models.PositiveSmallIntegerField(
        default=1,
    )

    preview_revision = models.PositiveIntegerField(
        default=1,
    )

    confirmed_revision = models.PositiveIntegerField(
        null=True,
        blank=True,
    )

    # Validation and processing summaries.
    reviewed_configuration = models.CharField(max_length=64, blank=True, default="")
    partial_approved = models.BooleanField(default=False)

    total_rows = models.PositiveIntegerField(default=0)
    valid_rows = models.PositiveIntegerField(default=0)
    invalid_rows = models.PositiveIntegerField(default=0)

    created_rows = models.PositiveIntegerField(default=0)
    updated_rows = models.PositiveIntegerField(default=0)
    skipped_rows = models.PositiveIntegerField(default=0)
    failed_rows = models.PositiveIntegerField(default=0)

    # Lifecycle timestamps.
    validation_completed_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    confirmed_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    processing_started_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    completed_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    expires_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    # Safe, administrator-facing explanation of a batch-level failure.
    # Never store exception tracebacks or credentials here.
    failure_message = models.TextField(
        blank=True,
        default="",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "profiles"
        ordering = ["-created_at", "-pk"]
        verbose_name = _("Import Batch")
        verbose_name_plural = _("Import Batches")

        indexes = [
            models.Index(
                fields=["status", "created_at"],
                name="pimp_status_created_idx",
            ),
            models.Index(
                fields=["kind", "created_at"],
                name="pimp_kind_created_idx",
            ),
        ]

        constraints = [
            models.CheckConstraint(
                condition=(
                    ~Q(status="QUEUED")
                    | Q(
                        confirmed_by__isnull=False,
                        confirmed_at__isnull=False,
                        confirmed_revision=F("preview_revision"),
                        confirmed_revision__isnull=False,
                        valid_rows__gt=0,
                    ) & ~Q(reviewed_configuration="")
                ),
                name="pimp_queued_confirmed",
            ),
            models.CheckConstraint(
                condition=Q(
                    valid_rows__lte=(
                        F("total_rows") - F("invalid_rows")
                    )
                ),
                name="pimp_valid_invalid_lte_total",
            ),
            models.CheckConstraint(
                condition=Q(
                    created_rows__lte=(
                        F("valid_rows")
                        - F("updated_rows")
                        - F("skipped_rows")
                        - F("failed_rows")
                    )
                ),
                name="pimp_outcomes_lte_valid",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        confirmed_by__isnull=True,
                        confirmed_at__isnull=True,
                        confirmed_revision__isnull=True,
                    )
                    | Q(
                        confirmed_by__isnull=False,
                        confirmed_at__isnull=False,
                        confirmed_revision__isnull=False,
                        confirmed_revision=F("preview_revision"),
                    )
                ),
                name="pimp_confirm_match",
            ),
                        
            models.CheckConstraint(
                condition=(
                    Q(onboarding_purpose="IDENTITY_ONLY")
                    | Q(
                        kind="STUDENTS",
                        onboarding_purpose="ACCOMMODATION_READY",
                    )
                ),
                name="pimp_valid_onboarding_purpose",
            ),
        ]

    def clean(self):
        """Validate confirmation and processing prerequisites."""
        super().clean()

        errors = {}

        if self.confirmed_at is None:
            if (
                self.confirmed_by_id is not None
                or self.confirmed_revision is not None
            ):
                errors["confirmed_at"] = (
                    "Confirmation metadata must be complete."
                )

        else:
            if self.confirmed_by_id is None:
                errors["confirmed_by"] = (
                    "A confirming administrator is required."
                )

            if self.confirmed_revision != self.preview_revision:
                errors["confirmed_revision"] = (
                    "The approved preview must match the current revision."
                )

        if (
            self.status == self.Status.PROCESSING
            and self.confirmed_at is None
        ):
            errors["status"] = (
                "An import cannot be processed before confirmation."
            )

        if errors:
            raise ValidationError(errors)

    @property
    def processed_rows(self):
        """Return the total number of rows with a processing outcome."""
        return (
            self.created_rows
            + self.updated_rows
            + self.skipped_rows
            + self.failed_rows
        )

    def __str__(self):
        return (
            f"{self.get_kind_display()} import "
            f"{str(self.pk)[:8]}"
        )


class ImportBatchRow(models.Model):
    """
    Preserve the validation and processing outcome of one source row.

    input_data contains personal information from the uploaded roster.
    It is temporary processing data, not permanent audit history.
    It must be cleared when the batch reaches its terminal state.
    """

    class Status(models.TextChoices):
        PENDING = "PENDING", _("Pending")
        VALID = "VALID", _("Valid")
        INVALID = "INVALID", _("Invalid")
        PROCESSING = "PROCESSING", _("Processing")
        CREATED = "CREATED", _("Created")
        UPDATED = "UPDATED", _("Updated")
        SKIPPED = "SKIPPED", _("Skipped")
        FAILED = "FAILED", _("Failed")

    class PlannedAction(models.TextChoices):
        CREATE = "CREATE", _("Create")
        UPDATE = "UPDATE", _("Update")
        SKIP = "SKIP", _("Skip")

    batch = models.ForeignKey(
        "profiles.ImportBatch",
        on_delete=models.PROTECT,
        related_name="rows",
    )

    # Physical row number in the source worksheet.
    # Row 1 contains the header.
    row_number = models.PositiveIntegerField()

    # Preserve the institutional identifier independently of the
    # temporary row payload so historical results remain searchable.
    institutional_id = models.CharField(
        max_length=10,
        blank=True,
        default="",
    )

    planned_action = models.CharField(
        max_length=10,
        choices=PlannedAction.choices,
        blank=True,
        default="",
    )

    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )

    # Only mapped institutional input is stored here.
    # Generated credentials must never be included.
    input_data = models.JSONField(
        default=dict,
        blank=True,
        encoder=DjangoJSONEncoder,
        help_text=_(
            "Temporary mapped roster data. Clear after processing."
        ),
    )
    
    source_error = models.TextField(
    blank=True,
    default="",
    help_text=_(
        "An error identified during source parsing or column mapping."
    ),
)

    plan_data = models.JSONField(
        default=dict,
        blank=True,
        help_text=_(
            "Temporary server-side representation of the reviewed import plan."
        ),
    )

    validation_errors = models.JSONField(
        default=dict,
        blank=True,
    )

    warnings = models.JSONField(
        default=list,
        blank=True,
    )

    # Link to the resulting profile without making historical
    # import records prevent legitimate profile deletion.
    student = models.ForeignKey(
        "profiles.Student",
        on_delete=models.SET_NULL,
        related_name="bulk_import_rows",
        null=True,
        blank=True,
    )

    staff = models.ForeignKey(
        "profiles.Staff",
        on_delete=models.SET_NULL,
        related_name="bulk_import_rows",
        null=True,
        blank=True,
    )

    result_message = models.TextField(
        blank=True,
        default="",
    )

    processed_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    # Set when input_data has been securely cleared.
    payload_cleared_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "profiles"
        ordering = ["row_number"]
        verbose_name = _("Import Batch Row")
        verbose_name_plural = _("Import Batch Rows")

        constraints = [
            models.UniqueConstraint(
                fields=["batch", "row_number"],
                name="pimprow_batch_row_unique",
            ),
            models.CheckConstraint(
                condition=Q(row_number__gte=2),
                name="pimprow_row_number_min",
            ),
            models.CheckConstraint(
                condition=(
                    Q(student__isnull=True)
                    | Q(staff__isnull=True)
                ),
                name="pimprow_one_target",
            ),
            models.CheckConstraint(
                condition=(
                    Q(payload_cleared_at__isnull=True)
                    | Q(
                        input_data={},
                        plan_data={},
                    )
                ),
                name="pimprow_purge_consistency",
            ),
        ]

        indexes = [
            models.Index(
                fields=["batch", "status"],
                name="pimprow_batch_status_idx",
            ),
            models.Index(
                fields=["batch", "institutional_id"],
                name="pimprow_batch_ident_idx",
            ),
        ]

    def clean(self):
        """Prevent a batch row from referencing the wrong profile type."""
        super().clean()

        errors = {}

        if self.student_id and self.staff_id:
            errors["student"] = (
                "An import row cannot reference both profile types."
            )

        if self.batch_id:
            if (
                self.batch.kind == ImportBatch.Kind.STUDENTS
                and self.staff_id
            ):
                errors["staff"] = (
                    "A student import row cannot reference a staff profile."
                )

            if (
                self.batch.kind == ImportBatch.Kind.STAFF
                and self.student_id
            ):
                errors["student"] = (
                    "A staff import row cannot reference a student profile."
                )

        if self.payload_cleared_at:
            if self.input_data:
                errors["input_data"] = (
                    "Cleared row payloads must not contain personal data."
                )

            if self.plan_data:
                errors["plan_data"] = (
                    "Cleared row payloads must not contain execution plans."
                )

        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"Import {str(self.batch_id)[:8]} · Row {self.row_number}"


class ImportCredential(models.Model):
    """Time-limited encrypted delivery envelope for an issued row."""

    row = models.OneToOneField(
        ImportBatchRow, on_delete=models.CASCADE, related_name="credential",
    )
    account = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    ciphertext = models.BinaryField(editable=False)
    credential_version = models.CharField(max_length=64, editable=False)
    expires_at = models.DateTimeField(db_index=True)


class ImportCredentialDownload(models.Model):
    """Record when and by whom an import credential file was delivered."""

    batch = models.ForeignKey(ImportBatch, on_delete=models.CASCADE)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
    )
    downloaded_at = models.DateTimeField(auto_now_add=True)
    count = models.PositiveIntegerField()


class ImportUpload(models.Model):
    """Private, bounded upload held only between upload and mapping."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    configuration = models.JSONField(encoder=DjangoJSONEncoder)
    filename = models.CharField(max_length=255)
    content = models.BinaryField(editable=False)
    expires_at = models.DateTimeField(db_index=True)
