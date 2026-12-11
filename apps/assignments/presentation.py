from django import forms
from django.db.models import Exists, OuterRef, Q


def scoped_building_labels(buildings):
    duplicates = buildings.filter(
        campus__name=OuterRef("campus__name"), name=OuterRef("name"), code=OuterRef("code"),
    ).exclude(pk=OuterRef("pk"))
    return buildings.select_related("campus__university").annotate(label_collision=Exists(duplicates))


def building_label(building):
    label = f"{building.name} · {building.campus.name} · {building.code}"
    if getattr(building, "label_collision", False):
        label += f" · {building.campus.university.code}"
    return label


def bed_label(bed):
    room = bed.room
    return f"{bed.code} · Room {room.full_code} · {building_label(room.floor.building)}"


def student_label(student):
    return f"{student.full_name} · {student.student_id}"


def student_search(term, prefix):
    condition = Q()
    for word in term.split():
        condition &= (
            Q(**{f"{prefix}student_id__icontains": word})
            | Q(**{f"{prefix}first_name__icontains": word})
            | Q(**{f"{prefix}middle_name__icontains": word})
            | Q(**{f"{prefix}last_name__icontains": word})
        )
    return condition


class CampusChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        if obj.label_collision:
            return f"{obj.name} · {obj.university.code}"
        return obj.name


class BuildingChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return building_label(obj)


class BedChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return bed_label(obj)


class StudentChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return student_label(obj)


class StudentMultipleChoiceField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj):
        return student_label(obj)
