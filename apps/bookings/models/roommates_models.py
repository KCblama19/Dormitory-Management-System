from django.db import models

from apps.profiles.student.models.student_models import Student


class RoommateGroup(models.Model):
    """A group of students who intend to apply for accommodation together."""

    name = models.CharField(max_length=100)
    organizer = models.ForeignKey(
        Student,
        on_delete=models.PROTECT,
        related_name="organized_roommate_groups",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class RoommateGroupMembership(models.Model):
    """A student on the group's current roster."""

    group = models.ForeignKey(
        RoommateGroup,
        on_delete=models.CASCADE,
        related_name="memberships",
    )
    student = models.ForeignKey(
        Student,
        on_delete=models.PROTECT,
        related_name="roommate_group_memberships",
    )
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["group", "student"],
                name="roommate_group_member_unique",
            ),
        ]