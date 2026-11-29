
"""Interactively provision complete student and building staff accounts."""

from datetime import date
from getpass import getpass

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from apps.accommodations.models import Building
from apps.core.exceptions import DomainError
from apps.core.models.gender_model import Gender
from apps.profiles.management.commands.import_profiles import _get_actor
from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.staff.services.staff_service import StaffService
from apps.profiles.student.models.student_models import Student
from apps.profiles.student.services.student_service import StudentService


class Command(BaseCommand):
    help = (
        "Create a student or building staff account "
        "together with its institutional profile."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--actor",
            required=True,
            help="Username or UUID of an active global administrator.",
        )

    def handle(self, *args, **options):
        """Collect account details and provision the complete identity."""
        actor = _get_actor(options["actor"])

        self.stdout.write(
            self.style.MIGRATE_HEADING("\nDMS Account Provisioning")
        )
        self.stdout.write("-" * 40)

        try:
            self._create_identity(actor)

        except (KeyboardInterrupt, EOFError):
            raise CommandError("Account creation cancelled.") from None

    def _create_identity(self, actor):
        """Collect and validate inputs before creating database records."""

        # Fail early when the required reference data is unavailable.
        genders = {
            gender.code: gender
            for gender in Gender.objects.filter(
                is_active=True,
                code__in=Gender.GenderType.values,
            ).order_by("code")
        }

        if not genders:
            raise CommandError(
                "No active gender records are available. "
                "Initialize the Gender reference data before "
                "creating accounts."
            )

        kind = self._get_account_type()
        identifier = self._get_identifier(kind)

        self.stdout.write(
            self.style.MIGRATE_HEADING("\nPersonal information")
        )

        first_name = self._read_required("First name: ")
        middle_name = input("Middle name (optional): ").strip()
        last_name = self._read_required("Last name: ")

        gender = self._get_gender(genders)
        email = input("Email (optional): ").strip() or None
        date_of_birth = self._get_date_of_birth()

        nationality = None
        building = None
        role = None

        # Collect only the institutional information relevant
        # to the selected account type.
        if kind == "student":
            self.stdout.write(
                self.style.MIGRATE_HEADING("\nStudent information")
            )
            nationality = self._get_nationality()

        else:
            self.stdout.write(
                self.style.MIGRATE_HEADING("\nStaff information")
            )
            building = self._get_building()
            role = self._get_staff_role()

        self.stdout.write(
            self.style.MIGRATE_HEADING("\nAccount security")
        )

        password = self._get_password()

        User = get_user_model()

        try:
            # The account and profile must succeed together.
            # If profile creation fails, the account is rolled back.
            with transaction.atomic():

                self._ensure_identifier_available(identifier)

                if kind == "student":

                    user = User.objects.create_student(
                        email=email,
                        date_of_birth=date_of_birth,
                        password=password,
                    )

                    StudentService.create_student(
                        actor=actor,
                        user=user,
                        student_id=identifier,
                        first_name=first_name,
                        middle_name=middle_name,
                        last_name=last_name,
                        gender=gender,
                        nationality=nationality,
                    )

                else:

                    user = User.objects.create_staff(
                        email=email,
                        date_of_birth=date_of_birth,
                        password=password,
                    )

                    StaffService.create_staff(
                        actor=actor,
                        user=user,
                        staff_id=identifier,
                        first_name=first_name,
                        middle_name=middle_name,
                        last_name=last_name,
                        gender=gender,
                        building=building,
                        role=role,
                    )

        except DjangoValidationError as exc:
            raise CommandError(
                "; ".join(exc.messages)
            ) from exc

        except (ValueError, DomainError) as exc:
            raise CommandError(str(exc)) from exc

        except IntegrityError as exc:
            raise CommandError(
                "Account creation failed because a database "
                "constraint was violated. Check for duplicate "
                "identifiers, email addresses or conflicting records."
            ) from exc

        self.stdout.write(
            self.style.SUCCESS(
                f"\nSuccessfully created {kind} account."
            )
        )

        self.stdout.write(f"Institutional ID: {identifier}")
        self.stdout.write(f"Name: {first_name} {last_name}")
        self.stdout.write(f"Email: {email or 'Not provided'}")

        self.stdout.write(
            "\nDeliver the temporary password securely "
            "to the account holder for account claiming."
        )

    def _read_required(self, prompt):
        """Request a non-empty value from the administrator."""
        while True:
            value = input(prompt).strip()

            if value:
                return value

            self.stderr.write(
                self.style.WARNING("This field is required.")
            )

    def _get_account_type(self):
        """Select one of the supported institutional account types."""
        while True:
            kind = input(
                "Account type (student/staff): "
            ).strip().lower()

            if kind in {"student", "staff"}:
                return kind

            self.stderr.write(
                self.style.WARNING(
                    "Select student or staff. Use createsuperuser "
                    "to create an administrator account."
                )
            )

    def _get_identifier(self, kind):
        """Collect an available institutional identifier."""
        label = "Student ID" if kind == "student" else "Staff ID"

        while True:
            identifier = input(f"{label}: ").strip()

            if not identifier or len(identifier) > 10:
                self.stderr.write(
                    self.style.WARNING(
                        "The identifier must contain 1–10 characters."
                    )
                )
                continue

            try:
                self._ensure_identifier_available(identifier)

            except CommandError as exc:
                self.stderr.write(self.style.WARNING(str(exc)))
                continue

            return identifier

    def _ensure_identifier_available(self, identifier):
        """Prevent identifier reuse across students and staff."""
        student_exists = Student.objects.filter(
            student_id=identifier
        ).exists()

        staff_exists = Staff.objects.filter(
            staff_id=identifier
        ).exists()

        if student_exists or staff_exists:
            raise CommandError(
                f"Institutional identifier '{identifier}' "
                "is already registered."
            )

    def _get_gender(self, genders):
        """Select an active gender by its institutional code."""
        self.stdout.write("\nAvailable genders:")

        for code, gender in genders.items():
            self.stdout.write(f"  {code} - {gender.name}")

        while True:
            code = input("Gender code: ").strip().upper()

            if code in genders:
                return genders[code]

            self.stderr.write(
                self.style.WARNING(
                    "Select one of the available gender codes."
                )
            )

    def _get_date_of_birth(self):
        """Validate the date format and reject future birth dates."""
        while True:
            value = input(
                "Date of birth (YYYY-MM-DD): "
            ).strip()

            try:
                date_of_birth = date.fromisoformat(value)

                # Require the advertised format consistently,
                # including on newer Python versions.
                if value != date_of_birth.isoformat():
                    raise ValueError

            except ValueError:
                self.stderr.write(
                    self.style.WARNING(
                        "Invalid date. Use YYYY-MM-DD, "
                        "for example 2003-04-08."
                    )
                )
                continue

            if date_of_birth > date.today():
                self.stderr.write(
                    self.style.WARNING(
                        "Date of birth cannot be in the future."
                    )
                )
                continue

            return date_of_birth

    def _get_nationality(self):
        """Collect a two-letter nationality code."""
        while True:
            nationality = input(
                "Nationality (ISO country code, e.g. LR): "
            ).strip().upper()

            if (
                len(nationality) == 2
                and nationality.isascii()
                and nationality.isalpha()
            ):
                return nationality

            self.stderr.write(
                self.style.WARNING(
                    "Enter a two-letter country code, "
                    "such as LR, CN or GH."
                )
            )

    def _get_building(self):
        """Display available buildings and select the assigned building."""
        buildings = Building.objects.all().order_by("pk")

        if not buildings.exists():
            raise CommandError(
                "No buildings are available. Create a building "
                "before provisioning building staff."
            )

        self.stdout.write("\nAvailable buildings:")

        for building in buildings.iterator():
            self.stdout.write(f"  {building.pk} - {building}")

        while True:
            building_pk = input(
                "Building primary key: "
            ).strip()

            try:
                return Building.objects.get(pk=building_pk)

            except (
                ValueError,
                DjangoValidationError,
                Building.DoesNotExist,
            ):
                self.stderr.write(
                    self.style.WARNING(
                        "Invalid building. Select an available "
                        "building primary key."
                    )
                )

    def _get_staff_role(self):
        """Select a supported operational role for building staff."""
        roles = {
            "BUILDING_STAFF": Staff.Role.BUILDING_STAFF,
            "BUILDING_MANAGER": Staff.Role.BUILDING_MANAGER,
        }

        self.stdout.write("\nAvailable staff roles:")

        for role_name, role in roles.items():
            self.stdout.write(f"  {role_name} - {role.label}")

        while True:
            selection = input(
                "Staff role [BUILDING_STAFF]: "
            ).strip().upper()

            # Building staff is the default operational role.
            selection = selection or "BUILDING_STAFF"

            if selection in roles:
                return roles[selection]

            self.stderr.write(
                self.style.WARNING(
                    "Select BUILDING_STAFF or BUILDING_MANAGER."
                )
            )

    def _get_password(self):
        """Collect and validate a temporary account claim password."""
        while True:
            password = getpass("Temporary claim password: ")
            confirmation = getpass("Confirm temporary password: ")

            if not password:
                self.stderr.write(
                    self.style.WARNING("Password cannot be empty.")
                )
                continue

            if password != confirmation:
                self.stderr.write(
                    self.style.WARNING("Passwords do not match.")
                )
                continue

            try:
                validate_password(password)

            except DjangoValidationError as exc:
                for message in exc.messages:
                    self.stderr.write(
                        self.style.WARNING(message)
                    )
                continue

            return password
