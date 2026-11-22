from django.db import models
from django.contrib.auth.models import AbstractUser
from django.utils.translation import gettext_lazy as _
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from apps.accounts.manager import UserManager
import logging
import uuid

logger = logging.getLogger(__name__)       

class User(AbstractUser):
    """
    Custom User model designed for controlled identity across the system.

    Key design principles:
    - Users are PROVISIONED by admin (no public registration)
    - Multiple identifiers supported (student_id, staff_id, email(only for admins), (phone are disable for now))
    - Authentication still uses Django's `username` internally

    Identifier strategy:
    - Students → username is system-generated (NOT student_id)
    - Staff/Admin → username is system-generated

    This allows:
    - Flexible login (via custom backend)
    """

    class AccountType(models.TextChoices):
        STUDENT = "STUDENT", _("Student")
        STAFF = "STAFF", _("Staff")
        ADMIN = "ADMIN", _("Administrator")
        
    class AccountStatus(models.TextChoices):
        ACTIVE = "ACTIVE", _("Active")
        LOCKED = "LOCKED", _("Locked")
        SUSPENDED = "SUSPENDED", _("Suspended")
        
        
    # -------------------------
    # Core Identity Fields
    # -------------------------
    
    # A unique uuid assign to the user,
    # for data integrity and uniqueness
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        unique=True,
        editable=False    
    )
    
    """
    Override the username field to be flexible 
    It will be generated if no username was given
    """
    username = models.CharField(max_length=150, unique=True, blank=True, null=True)
    
    # Student-specific identifier (optional for staff/admin)
    student_id = models.CharField(
        _("student ID"),
        max_length=50,
        unique=True,
        null=True,
        blank=True,
        help_text=_("Unique student identifier for student users"),
    )
    
    staff_id = models.CharField(
        _("staff ID"),
        max_length=50,
        unique=True,
        null=True,
        blank=True,
        help_text=_("Unique identifier for staff or admin users")
    )

    # Email is required for staff/admin login
    email = models.EmailField(
        _("email address"),
        unique=True,
        null=True,  
        blank=True,
        validators=[validate_email]
    )
    
    phone_number = models.CharField(
        _("phone number"),
        max_length=20,
        unique=True,
        null=True,
        blank=True,
    )

    # Account Type determines user behavior and permissions
    account_type = models.CharField(
        max_length=20,
        choices=AccountType.choices,
        help_text=_("Designates the role and permission of the user in the system"),
    )
    
    # ---------------------------------
    # Verification / Activation Fields
    # ---------------------------------
    
    accountStatus = models.CharField(
        max_length=20,
        choices=AccountStatus.choices
    )
    
    is_claimed = models.BooleanField(
        default=False,
        help_text=_("Indicates whether the user has claimed their account"),
    )
    
    # This field is used for claim-based verification
    date_of_birth = models.DateField(
        null=True,
        blank=True,
        help_text=_("Used for identity verification during claim flow"),
    )
    
    # ---------------------------
    # Django Auth Configuration
    # ---------------------------
    
    USERNAME_FIELD = "username"
    REQUIRED_FIELDS = ["email", "date_of_birth"]
    
    objects = UserManager()
    
    # ---------------------------
    # Model Validation
    # ---------------------------
    
    def clean(self):
        """
        Enforce role-based constraints.
        
        Ensures:
        - Students MUST have student_id
        - Staff/Admin MUST have staff_id or email
        """
        
        if self.account_type == self.AccountType.STUDENT:
            if not self.student_id:
                raise ValidationError(
                    _("Students must have a student ID")
                )
            
        if self.account_type in [self.AccountType.STAFF, self.AccountType.ADMIN]:
            if not (self.staff_id or self.email):
                raise ValidationError(
                    _("Staff/Admin must have a staff id or an email")
                    )
        
        
    # -----------------------------
    # Utility Methods
    # -----------------------------
    
    def __str__(self):
        """
        Human-readable representation of the user.

        Helps with admin panel, logs, and debugging.
        """
        if self.account_type == self.AccountType.STUDENT:
            return f"Student ({self.student_id})"
        if self.account_type == self.AccountType.STAFF:
            return f"Staff {self.staff_id} ({self.email})"
        
        return f"Admin {self.staff_id} ({self.email})"
    
    # DERIVED FIELDS
    # Return True or False based on the user role 
    @property
    def is_student(self):
        return self.account_type == self.AccountType.STUDENT
    @property
    def is_staff_member(self):
        return self.account_type == self.AccountType.STAFF
    @property
    def is_admin_user(self):
        return self.account_type == self.AccountType.ADMIN
    
    @property
    def primary_identifier(self):
        """
        Returns the main identifier for display/logging purpose.
        """
        return self.student_id or self.staff_id or self.email or self.username
    
    def save(self, *args, **kwargs):
        # Enforce validation before saving
        # Only run full_clean if the save did not originate from a Form/Admin panel
        # Django forms pass a clean object, but scripts usually don't
        if not kwargs.get('force_insert') and not kwargs.get('force_update'):
            try:
                self.full_clean()
            except ValidationError as e:
                logger.warning(
                    f"Validation failed for Student. Data: {self.__dict__}. Errors: {e.message_dict}"
                )
                raise e
        super().save(*args, **kwargs)