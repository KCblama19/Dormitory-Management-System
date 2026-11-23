from django.db import models


class ProgramQuerySet(models.QuerySet):
    """Query academic programs for administration and enrollment."""

    def active(self):
        return self.filter(is_active=True)

    def available_for_enrollment(self):
        """Return active programs whose linked catalog records are active."""
        return self.active().filter(
            models.Q(degree__isnull=True) | models.Q(degree__is_active=True),
            models.Q(major__isnull=True)
            | models.Q(major__is_active=True, major__department__is_active=True),
        ).exclude(
            models.Q(program_type="DEGREE", degree__isnull=True)
            | models.Q(program_type="DEGREE", major__isnull=True),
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
