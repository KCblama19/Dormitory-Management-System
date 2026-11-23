"""Interactive creation of complete student and staff identities."""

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
    help = "Create a student or building staff account together with its profile."

    def add_arguments(self, parser):
        parser.add_argument("--actor", required=True, help="Username or UUID of an active global admin.")

    def handle(self, *args, **options):
        """Collect profile fields and commit both records in one transaction."""
        actor = _get_actor(options["actor"])
        kind = input("Account type (student/staff): ").strip().lower()
        if kind not in {"student", "staff"}:
            raise CommandError("Select student or staff; use createsuperuser for administrators.")

        identifier = input("Student ID: " if kind == "student" else "Staff ID: ").strip()
        if not identifier or len(identifier) > 10:
            raise CommandError("Institutional ID must contain 1–10 characters.")
        first_name = input("First name: ").strip()
        middle_name = input("Middle name (optional): ").strip()
        last_name = input("Last name: ").strip()
        gender_pk = input("Gender primary key: ").strip()
        email = input("Email (optional): ").strip() or None
        try:
            date_of_birth = date.fromisoformat(input("Date of birth (YYYY-MM-DD): ").strip())
            gender = Gender.objects.get(pk=gender_pk)
        except (ValueError, Gender.DoesNotExist) as exc:
            raise CommandError("Invalid date of birth or unknown gender.") from exc

        nationality = None
        building = None
        role = Staff.Role.BUILDING_STAFF
        if kind == "student":
            nationality = input("Nationality (ISO country code, e.g. LR): ").strip().upper()
        else:
            try:
                building = Building.objects.get(pk=input("Building primary key: ").strip())
            except (ValueError, Building.DoesNotExist) as exc:
                raise CommandError("Unknown building primary key.") from exc
            role = input("Role (BUILDING_STAFF/BUILDING_MANAGER) [BUILDING_STAFF]: ").strip() or role

        password = getpass("Temporary claim password: ")
        if password != getpass("Confirm temporary password: "):
            raise CommandError("Passwords do not match.")
        try:
            validate_password(password)
            User = get_user_model()
            with transaction.atomic():
                if Student.objects.filter(student_id=identifier).exists() or Staff.objects.filter(staff_id=identifier).exists():
                    raise CommandError("Institutional identifier is already registered.")
                if kind == "student":
                    user = User.objects.create_student(
                        email=email, date_of_birth=date_of_birth, password=password,
                    )
                    StudentService.create_student(
                        actor=actor, user=user, student_id=identifier, first_name=first_name,
                        middle_name=middle_name, last_name=last_name, gender=gender,
                        nationality=nationality,
                    )
                else:
                    user = User.objects.create_staff(
                        email=email, date_of_birth=date_of_birth, password=password,
                    )
                    StaffService.create_staff(
                        actor=actor, user=user, staff_id=identifier,
                        first_name=first_name, middle_name=middle_name, last_name=last_name,
                        gender=gender, building=building, role=role,
                    )
        except (ValueError, DjangoValidationError, IntegrityError, DomainError) as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(self.style.SUCCESS(f"Created {kind} profile {identifier}."))
        self.stdout.write("Deliver the temporary password securely for account claiming.")
