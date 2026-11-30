from django.db import models


class ProgramQuerySet(models.QuerySet):
    """Query academic programs for administration and enrollment."""

    def active(self):
        return self.filter(is_active=True)

    def available_for_enrollment(self):
        """
        Return structurally valid programs with active catalog records.

        Program availability must not depend solely on is_active,
        because academic dependencies can become unavailable.
        """

        return self.active().filter(
            models.Q(degree__isnull=True)
            | models.Q(degree__is_active=True),

            models.Q(major__isnull=True)
            | models.Q(
                major__is_active=True,
                major__department__is_active=True,
            ),
        ).exclude(
            # Degree-bearing programs require both relationships.
            models.Q(
                program_type="DEGREE",
                degree__isnull=True,
            )
            | models.Q(
                program_type="DEGREE",
                major__isnull=True,
            )

            # Language programs must not carry either relationship.
            | models.Q(
                program_type="LANGUAGE",
                degree__isnull=False,
            )
            | models.Q(
                program_type="LANGUAGE",
                major__isnull=False,
            )
        )

    def degree_programs(self):
        return self.filter(program_type="DEGREE")

    def language_programs(self):
        return self.filter(program_type="LANGUAGE")

    def exchange_programs(self):
        return self.filter(program_type="EXCHANGE")

    def visiting_programs(self):
        return self.filter(program_type="VISITING")

    def short_term_programs(self):
        return self.filter(program_type="SHORT_TERM")

    def chinese_taught(self):
        return self.filter(instruction_language="ZH")

    def english_taught(self):
        return self.filter(instruction_language="EN")

    def search(self, term: str):
        return self.filter(models.Q(code__icontains=term) | models.Q(name__icontains=term))
