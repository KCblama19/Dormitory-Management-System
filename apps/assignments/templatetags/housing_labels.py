from django import template

from apps.assignments.presentation import bed_label, building_label, student_label

register = template.Library()
register.filter("housing_bed", bed_label)
register.filter("housing_building", building_label)
register.filter("housing_student", student_label)
