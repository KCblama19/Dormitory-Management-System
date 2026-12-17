from django.db import transaction

from apps.bookings.models.roommates_models import (
    RoommateGroup, 
    RoommateGroupMembership
)
from apps.core.db.locking import get_locked_instance
from apps.core.exceptions import NotFoundError, PermissionDenied, ValidationError
from apps.core.policies.actor import current_actor
from apps.core.policies.booking_policy import BookingPolicy
from apps.profiles.student.models.student_models import Student


@transaction.atomic
def save_roommate_group(*, actor, name, roommate_numbers, group_id=None):
    """Create or edit the organizer's roommate group and its current roster."""
    if not BookingPolicy.is_student_account(actor):
        raise PermissionDenied("Only active students can manage roommate groups.")

    name = name.strip()
    if not name or len(name) > RoommateGroup._meta.get_field("name").max_length:
        raise ValidationError("Enter a valid roommate group name.")

    try:
        organizer_id = Student.objects.values_list("pk", flat=True).get(
            user_id=actor.pk,
        )
    except Student.DoesNotExist as exc:
        raise PermissionDenied("A student profile is required.") from exc

    numbers = set(roommate_numbers)
    if not numbers:
        raise ValidationError("Enter at least one roommate's student number.")

    matched = list(
        Student.objects.filter(student_id__in=numbers)
        .values_list("pk", "student_id")
    )
    if len(matched) != len(numbers) or {str(number) for _, number in matched} != numbers:
        raise ValidationError("One or more student numbers could not be added.")

    roommate_ids = {student_pk for student_pk, _ in matched}
    if organizer_id in roommate_ids:
        raise ValidationError("Your own student number is added automatically.")

    roster_ids = roommate_ids | {organizer_id}

    # Take student locks in the same order as booking submission and consent.
    # The group row comes after the student locks and protects the roster edit.
    students = {
        student_pk: get_locked_instance(Student, student_pk, mode="exclusive")
        for student_pk in sorted(roster_ids)
    }
    actor = current_actor(actor, lock=True)
    if not BookingPolicy.is_student_account(actor) or students[organizer_id].user_id != actor.pk:
        raise PermissionDenied("You can only manage your own roommate groups.")

    locked_numbers = {str(students[student_pk].student_id) for student_pk in roommate_ids}
    if locked_numbers != numbers or any(
        students[student_pk].user_id is None
        or not BookingPolicy.is_student_account(students[student_pk].user)
        for student_pk in roommate_ids
    ):
        raise ValidationError("One or more student numbers could not be added.")

    if group_id is None:
        group = RoommateGroup.objects.create(name=name, organizer_id=organizer_id)
    else:
        try:
            group = RoommateGroup.objects.select_for_update().get(
                pk=group_id,
                organizer_id=organizer_id,
            )
        except RoommateGroup.DoesNotExist as exc:
            raise NotFoundError("Roommate group not found.") from exc

        if group.name != name:
            group.name = name
            group.save(update_fields=["name"])

    memberships = RoommateGroupMembership.objects.filter(group=group)
    current_ids = set(memberships.values_list("student_id", flat=True))

    memberships.filter(student_id__in=current_ids - roster_ids).delete()
    RoommateGroupMembership.objects.bulk_create(
        [
            RoommateGroupMembership(group=group, student_id=student_pk)
            for student_pk in sorted(roster_ids - current_ids)
        ]
    )
    return group
