
"""Tests for institutional roster reference resolution."""

from django.test import TestCase
from django.utils.translation import override

from apps.accommodations.models import (
    BedConfiguration,
    Building,
    Campus,
)
from apps.core.models.gender_model import Gender

from apps.profiles.bulk_import.forms import (
    StudentImportRowForm,
)
from apps.profiles.bulk_import.references import (
    parse_reference_mappings,
    resolve_row_references,
)
from apps.profiles.bulk_import.tabular import ImportRow

from apps.university.models import University


class ProfileImportReferenceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.gender, _ = Gender.objects.get_or_create(
            code="M",
            defaults={"name": "Male"},
        )

        cls.university = University.objects.create(
            code="UNI1",
            name="First University",
        )

        cls.other_university = University.objects.create(
            code="UNI2",
            name="Second University",
        )

        cls.campus = cls.create_campus(
            university=cls.university,
            code="MAIN",
            name="Main Campus",
        )

        cls.other_campus = cls.create_campus(
            university=cls.other_university,
            code="MAIN",
            name="Main Campus",
        )

        cls.unique_campus = cls.create_campus(
            university=cls.university,
            code="NORTH",
            name="North Campus",
        )

        configuration = BedConfiguration.objects.create(
            name="Two-bed configuration",
            bed_count=2,
        )

        cls.building = cls.create_building(
            campus=cls.campus,
            configuration=configuration,
        )

        cls.other_building = cls.create_building(
            campus=cls.other_campus,
            configuration=configuration,
        )

    @staticmethod
    def create_campus(*, university, code, name):
        return Campus.objects.create(
            university=university,
            code=code,
            name=name,
            address="University Road",
            city="Taiyuan",
            province="Shanxi",
            country="CN",
            timezone="Asia/Shanghai",
        )

    @staticmethod
    def create_building(*, campus, configuration):
        return Building.objects.create(
            campus=campus,
            building_number="1",
            name="Dormitory A",
            code="DORM-A",
            student_population=(
                Building.StudentPopulation.INTERNATIONAL
            ),
            gender_policy=Building.GenderPolicy.MALE_ONLY,
            max_floors=1,
            default_bed_configuration=configuration,
        )

    def resolve(self, kind="students", **values):
        return resolve_row_references(
            kind,
            ImportRow(
                number=2,
                values=values,
            ),
        )

    def test_gender_code_is_resolved(self):
        row = self.resolve(gender="M")

        self.assertFalse(row.error)

        self.assertEqual(
            row.values["gender_id"],
            self.gender.pk,
        )

        self.assertNotIn(
            "gender",
            row.values,
        )

    def test_gender_name_is_resolved(self):
        row = self.resolve(gender="Male")

        self.assertFalse(row.error)

        self.assertEqual(
            row.values["gender_id"],
            self.gender.pk,
        )

    def test_unknown_gender_is_rejected(self):
        row = self.resolve(
            gender="Unrecognized",
        )

        self.assertIn(
            "gender",
            row.error,
        )

    def test_inactive_gender_is_rejected(self):
        Gender.objects.filter(
            pk=self.gender.pk,
        ).update(is_active=False)

        row = self.resolve(gender="M")

        self.assertIn(
            "inactive",
            row.error,
        )

    def test_country_name_is_normalized(self):
        with override("en"):
            row = self.resolve(
                nationality="Liberia",
            )

        self.assertFalse(row.error)

        self.assertEqual(
            row.values["nationality"],
            "LR",
        )

    def test_lowercase_country_code_is_normalized(self):
        row = self.resolve(
            nationality="lr",
        )

        self.assertFalse(row.error)

        self.assertEqual(
            row.values["nationality"],
            "LR",
        )

    def test_unknown_country_is_rejected(self):
        row = self.resolve(
            nationality="Unknown country",
        )

        self.assertIn(
            "nationality",
            row.error,
        )

    def test_unique_campus_code_is_resolved(self):
        row = self.resolve(
            campus_code="NORTH",
        )

        self.assertFalse(row.error)

        self.assertEqual(
            row.values["campus_id"],
            self.unique_campus.pk,
        )

    def test_ambiguous_campus_requires_university_scope(self):
        row = self.resolve(
            campus_code="MAIN",
        )

        self.assertIn(
            "Multiple matching references",
            row.error,
        )

    def test_university_scope_resolves_correct_campus(self):
        row = self.resolve(
            campus_code="MAIN",
            university_code="UNI1",
        )

        self.assertFalse(row.error)

        self.assertEqual(
            row.values["campus_id"],
            self.campus.pk,
        )

    def test_inactive_duplicate_does_not_remove_ambiguity(self):
        Campus.objects.filter(
            pk=self.other_campus.pk,
        ).update(is_active=False)

        row = self.resolve(
            campus_code="MAIN",
        )

        self.assertIn(
            "Multiple matching references",
            row.error,
        )

    def test_inactive_campus_is_rejected(self):
        Campus.objects.filter(
            pk=self.unique_campus.pk,
        ).update(is_active=False)

        row = self.resolve(
            campus_code="NORTH",
        )

        self.assertIn(
            "inactive",
            row.error,
        )

    def test_both_campus_code_and_database_id_are_rejected(self):
        row = self.resolve(
            campus_code="NORTH",
            campus_id=self.campus.pk,
        )

        self.assertIn(
            "not both",
            row.error,
        )

    def test_unknown_campus_is_not_created(self):
        before = Campus.objects.count()

        row = self.resolve(
            campus_code="UNKNOWN",
        )

        self.assertTrue(row.error)

        self.assertEqual(
            Campus.objects.count(),
            before,
        )

    def test_ambiguous_building_is_rejected(self):
        row = self.resolve(
            kind="staff",
            building_code="DORM-A",
        )

        self.assertIn(
            "Multiple matching references",
            row.error,
        )

    def test_building_hierarchy_scope_is_respected(self):
        row = self.resolve(
            kind="staff",
            university_code="UNI2",
            campus_code="MAIN",
            building_code="DORM-A",
        )

        self.assertFalse(row.error)

        self.assertEqual(
            row.values["building_id"],
            self.other_building.pk,
        )

    def test_inactive_building_is_rejected(self):
        Building.objects.filter(
            pk=self.building.pk,
        ).update(is_active=False)

        row = self.resolve(
            kind="staff",
            university_code="UNI1",
            campus_code="MAIN",
            building_code="DORM-A",
        )

        self.assertIn(
            "inactive",
            row.error,
        )

    def test_existing_database_id_fields_are_preserved(self):
        row = self.resolve(
            gender_id=self.gender.pk,
            campus_id=self.campus.pk,
        )

        self.assertFalse(row.error)

        self.assertEqual(
            row.values["gender_id"],
            self.gender.pk,
        )

        self.assertEqual(
            row.values["campus_id"],
            self.campus.pk,
        )

    def test_resolved_row_is_compatible_with_existing_form(self):
        row = self.resolve(
            student_id="0000000001",
            first_name="Amara",
            last_name="Mensah",
            date_of_birth="2003-04-08",
            gender="Male",
            nationality="LR",
        )

        self.assertFalse(row.error)

        form = StudentImportRowForm(
            row.values,
        )

        self.assertTrue(
            form.is_valid(),
            form.errors,
        )

        self.assertEqual(
            form.cleaned_data["student_id"],
            "0000000001",
        )

    def test_batch_aliases_resolve_in_unicode_and_building_scope(self):
        north_building = self.create_building(
            campus=self.unique_campus, configuration=self.building.default_bed_configuration,
        )
        config = parse_reference_mappings(
            "明向校区 = Main Campus\nNorth site = NORTH\nMAIN | 一号楼 = DORM-A",
            self.university.pk,
        )
        for campus, building, expected in (
            (" 明向校区 ", " 一号楼 ", self.building),
            ("nOrTh SiTe", " dormitory a ", north_building),
            ("main campus", "dorm-a", self.building),
        ):
            with self.subTest(campus=campus, building=building):
                resolved = resolve_row_references(
                    "students", ImportRow(2, {"campus": campus, "building": building}),
                    reference_config=config,
                )
                self.assertFalse(resolved.error)
                self.assertEqual(resolved.values, {"campus_id": expected.campus_id, "building_id": expected.pk})

    def test_conflicting_student_placement_inputs_fail(self):
        config = {"university_id": self.university.pk}
        for values, message in (
            ({"campus": "MAIN", "university_code": "UNI2"}, "conflicts"),
            ({"campus_id": self.other_campus.pk}, "campus"),
            ({"campus": "NORTH", "building_id": self.building.pk}, "within the resolved campus"),
            ({"campus": "MAIN", "building": "DORM-A", "building_code": "DORM-A"}, "one reference"),
            ({"building": "DORM-A"}, "Supply a row campus"),
        ):
            with self.subTest(values=values):
                row = resolve_row_references("students", ImportRow(2, values), reference_config=config)
                self.assertIn(message, row.error)

    def test_context_alone_leaves_student_placement_empty(self):
        row = resolve_row_references(
            "students", ImportRow(2, {"student_id": "001"}), reference_config={"university_id": self.university.pk},
        )
        self.assertEqual(row.values, {"student_id": "001"})
        self.assertFalse(row.error)

    def test_inactive_student_building_and_university_context_are_rejected(self):
        self.building.is_active = False
        self.building.save(update_fields=["is_active"])
        self.assertIn("inactive", self.resolve(campus_id=self.campus.pk, building_code="DORM-A").error)
        University.objects.filter(pk=self.university.pk).update(is_active=False)
        row = resolve_row_references(
            "students", ImportRow(2, {"campus": "MAIN"}), reference_config={"university_id": self.university.pk},
        )
        self.assertIn("inactive", row.error)

    def test_previously_invalid_row_is_not_resolved(self):
        original = ImportRow(
            number=2,
            values={"gender": "Male"},
            error="Existing parsing error.",
        )

        result = resolve_row_references(
            "students",
            original,
        )

        self.assertEqual(
            result,
            original,
        )
