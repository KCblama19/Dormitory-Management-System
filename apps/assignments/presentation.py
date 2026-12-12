from django import forms
from django.db.models import Q

from apps.accommodations.presentation import bed_label, building_label, campus_label, scoped_building_labels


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
        return campus_label(obj)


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
