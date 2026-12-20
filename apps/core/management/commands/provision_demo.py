"""Provision a small, fictional, transactionally consistent demonstration."""
from datetime import date, timedelta
import os
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.accounts.services.claim_service import ClaimService
from apps.accommodations.models import Building
from apps.accommodations.services.bed_config_service import BedConfigurationService
from apps.accommodations.services.building_service import BuildingService
from apps.accommodations.services.campus_service import CampusService
from apps.accommodations.services.floor_service import FloorService
from apps.accommodations.services.room_service import RoomService
from apps.assignments.services.allocation_service import AllocationService
from apps.assignments.services.assignment_service import AssignmentService
from apps.assignments.services.transfer_service import TransferService
from apps.bookings.services.booking_period_service import create_booking_period
from apps.bookings.services.booking_service import BookingService
from apps.core.models.gender_model import Gender
from apps.profiles.provisioning.service import IdentityProvisioningService
from apps.profiles.staff.models.staff_models import Staff
from apps.profiles.student.models.academic_year import AcademicYear
from apps.profiles.student.models.student_models import Student
from apps.university.models import University
from apps.university.service import UniversityService


class Command(BaseCommand):
    help = "Create fictional CampusDorm demonstration records in a verified local development database."

    def add_arguments(self, parser):
        parser.add_argument("--database-name", required=True)

    @transaction.atomic
    def handle(self, *args, **options):
        database = settings.DATABASES["default"]
        if settings.PRODUCTION or database["HOST"] != "127.0.0.1" or options["database_name"] != database["NAME"]:
            raise CommandError("Explicitly select the configured local development database.")
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_database(), inet_server_addr(), inet_server_port()")
            name, address, port = cursor.fetchone()
            if (name, str(address), str(port)) != (database["NAME"], database["HOST"], str(database["PORT"])):
                raise CommandError("Connected database identity differs from the requested target.")
            cursor.execute("SELECT pg_advisory_xact_lock(111010)")
        marker = "D11DEMO"
        if University.objects.filter(code=marker).exists():
            self.stdout.write("Demonstration already provisioned. Existing records retained.")
            return
        if User.objects.filter(email="demo.admin@example.test").exists():
            raise CommandError("Demonstration administrator already exists without its university marker.")
        password = os.environ.get("DMS_DEMO_PASSWORD")
        if not password:
            raise CommandError("Set DMS_DEMO_PASSWORD to a fictional demonstration password.")
        admin = User.objects.create_superuser(email="demo.admin@example.test", password=password)
        university = UniversityService.create_university(actor=admin, code=marker, name="Cedar Valley University")
        campus = CampusService.create_campus(actor=admin, university=university, name="River Campus",
                                             code="RIVER", country="CN", address="1 Demo Road", city="Demo City", timezone="Asia/Shanghai")
        secondary = CampusService.create_campus(actor=admin, university=university, name="Hill Campus",
                                                code="HILL", country="CN", address="1 Demo Road", city="Demo City", timezone="Asia/Shanghai")
        twin = BedConfigurationService.create_configuration(actor=admin, name="Demo Twin", bed_count=2)
        single = BedConfigurationService.create_configuration(actor=admin, name="Demo Accessible Single", bed_count=1)
        def building_at(site, number, code, name):
            return BuildingService.create_building(actor=admin, campus=site, building_number=number, code=code,
                name=name, student_population=Building.StudentPopulation.INTERNATIONAL,
                gender_policy=Building.GenderPolicy.MIXED, max_floors=4, default_bed_configuration=twin)
        building = building_at(campus, "11", "BIRCH", "Birch Hall")
        other = building_at(secondary, "21", "CEDAR", "Cedar Hall")
        rooms = []
        for site_building in (building, other):
            for index in range(2):
                floor = FloorService.create_floor(actor=admin, building=site_building, max_rooms_per_floor=4)
                for position in range(4):
                    room = RoomService.create_room(actor=admin, floor=floor,
                        bed_configuration_override=single if position == 3 else None)
                    if site_building == building:
                        rooms.append(room)
        day = timezone.localdate(timezone=ZoneInfo(campus.timezone))
        year = AcademicYear.objects.filter(is_current=True).first()
        if not year:
            year = AcademicYear.objects.create(name="Demo academic year", start_date=day - timedelta(days=30),
                end_date=day + timedelta(days=180), is_current=True)
        gender = Gender.objects.get(code="M")
        def activate(result):
            user = ClaimService.update_user_password(result.account, password,
                expected_auth_hash=result.account.get_session_auth_hash())
            if user is None:
                raise CommandError("Fictional account activation failed.")
            return user
        def staff(identifier, name, role, location):
            result = IdentityProvisioningService.provision_staff(actor=admin, staff_id=identifier,
                first_name=name, last_name="Demo", gender=gender, building=location,
                role=role, date_of_birth=date(1990, 1, 1))
            return activate(result)
        manager = staff("DEMO-MGR", "Morgan", Staff.Role.BUILDING_MANAGER, building)
        worker = staff("DEMO-STAFF", "Casey", Staff.Role.BUILDING_STAFF, building)
        staff("DEMO-HILL", "Robin", Staff.Role.BUILDING_MANAGER, other)
        students = []
        for index, name in enumerate(("Avery", "Jordan", "Taylor", "Jamie", "Riley", "Drew"), 1):
            result = IdentityProvisioningService.provision_student(actor=admin, student_id=f"DEMO{index:03}",
                first_name=name, last_name="Demo", gender=gender, nationality="LR",
                date_of_birth=date(2003, 1, 1), campus=campus, building=building,
                placement_start_date=day - timedelta(days=3), placement_reason="Fictional demonstration",
                eligibility_status=Student.EligibilityStatus.ELIGIBLE)
            activate(result)
            result.profile.refresh_from_db()
            students.append(result.profile)
        def reserve(student):
            return AllocationService.execute_automatic_allocation(actor=admin, student=student, building=building,
                expected_check_in=day, check_in_deadline=day, grace_period_days=2)
        occupied = AssignmentService.check_in(actor=worker, assignment=reserve(students[0]))
        departing = AssignmentService.check_in(actor=worker, assignment=reserve(students[1]))
        reserve(students[2])
        AssignmentService.request_checkout(actor=students[1].user, assignment=departing,
            requested_checkout_date=day, reason="Fictional departure")
        TransferService.request_transfer(actor=students[0].user, source_assignment=occupied,
            destination_bed=rooms[4].beds.first(), reason="Fictional room move", requested_move_date=day)
        AllocationService.prepare_manual_allocation(actor=worker, students=[students[3]], building=building,
            selected_beds_by_student={students[3].pk: rooms[5].beds.first().pk},
            expected_check_in=day, check_in_deadline=day)
        now = timezone.now()
        period = create_booking_period(actor=manager, building_id=building.pk, name="Demo intake",
            opens_at=now - timedelta(hours=2), closes_at=now + timedelta(days=7), academic_year=year)
        BookingService.submit_solo(actor=students[4].user, room_id=rooms[6].pk, period_id=period.pk,
            planned_check_in=day, bed_id=rooms[6].beds.first().pk)
        self.stdout.write(self.style.SUCCESS("Fictional demonstration provisioned."))
