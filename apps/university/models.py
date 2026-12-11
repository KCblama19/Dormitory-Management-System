from django.db import models
from django.utils.translation import gettext_lazy as _

# Abstract Models
from apps.core.abstract_models.timestamp_models import TimeStampModel
from apps.core.timezones import validate_iana_timezone


"""
This Model represents the university operating this 
dormitory management system holds the University basic
information.

A single deployment is intended for one university, 
but the model supports multiple campuses, including campuses
located in different countries.
"""
class UniversityQuerySet(models.QuerySet):
    """
    Reusable queries for University operations
    """
    def active(self):
        return self.filter(is_active=True)
    
    def inactive(self):
        return self.filter(is_active=False)
    
    def search(self, term):
        return self.filter(
            models.Q(code__icontains=term)
            | models.Q(name__icontains=term)
        )
        
class University(TimeStampModel):
    
    code = models.CharField(
        _("University Code"),
        max_length=20, 
        help_text=_("The code could be the abbreviation of the university name")       
    )
    name = models.CharField(
        _("University Name"),
        max_length=255,
        unique=True,
        blank=False,        
    )
    website = models.URLField(
        _("University Website"),
        blank=True
    )
    default_timezone = models.CharField(
        "Default timezone",
        max_length=64,
        blank=True,
        validators=[validate_iana_timezone],
        help_text="Optional starting suggestion for new campuses.",
    )
    is_active = models.BooleanField(
        default=True
    )
    
    class Meta:
        ordering = ["-name"]
        verbose_name = "University"
        verbose_name_plural = "Universities"
    
    def __str__(self):
        return f"{self.name}"
