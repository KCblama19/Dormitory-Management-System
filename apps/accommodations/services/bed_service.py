from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from apps.core.audit.services import record
from apps.assignments.services.commitment_queries import (
    beds_with_housing_commitments,
    beds_requiring_valid_position,
)

# MODELS
from apps.accommodations.models import (
    Bed,
    BedConfiguration,
    Room,
)
from apps.accommodations.models.building.building_model import Building
from apps.accommodations.models.floor.floor_model import Floor

# DATABASE LOCKING
from apps.core.db.locking import get_locked_instance

# POLICIES
from apps.core.policies import AccommodationPolicy

# APPLICATION EXCEPTIONS
from apps.core.exceptions import (
    ConflictError,
    NotFoundError,
    PermissionDenied,
    ValidationError,
)


class BedService:
    """
    Manages physical beds within accommodation rooms.

    A room's effective bed configuration determines its physical capacity.
    Bed positions are allocated automatically, starting with the lowest
    unused positive position.

    Locking protocol:
        Building (shared)
        -> Floor (shared)
        -> Room (exclusive)
        -> BedConfiguration (shared)
        -> Bed (exclusive, when modifying an existing bed)

    The room-level exclusive lock serializes bed operations within the
    same room while allowing operations on different rooms to proceed
    concurrently.
    """

    # ------------------------------------------------------------------
    # LOCKING
    # ------------------------------------------------------------------

    @staticmethod
    def _get_locked_room(room: Room):
        """
        Lock and refresh the room's hierarchy and effective configuration.

        The initial relationship lookups are deliberately unlocked. They
        only identify the parent rows needed to acquire locks in the
        correct hierarchy order.
        """

        try:
            room_reference = Room.objects.values("floor_id").get(
                pk=room.pk
            )

            floor_reference = Floor.objects.values(
                "building_id"
            ).get(pk=room_reference["floor_id"])

        except (Room.DoesNotExist, Floor.DoesNotExist) as exc:
            raise NotFoundError(
                "The requested room or its floor could not be found."
            ) from exc

        # Ancestors must be locked before their descendants.
        BedService._get_locked_building(
            floor_reference["building_id"]
        )

        floor = BedService._get_locked_floor(
            room_reference["floor_id"]
        )

        try:
            locked_room = get_locked_instance(
                Room,
                room.pk,
                mode="exclusive",
            )
        except Room.DoesNotExist as exc:
            raise NotFoundError(
                "The requested room could not be found."
            ) from exc

        # The room's parent relationship must not have changed while
        # the hierarchy locks were being acquired.
        if locked_room.floor_id != floor.pk:
            raise ConflictError(
                "The room's floor changed during the operation. "
                "Please retry."
            )

        # Refresh the room with the current inheritance hierarchy.
        locked_room = (
            Room.objects
            .select_related(
                "floor",
                "floor__building",
            )
            .get(pk=locked_room.pk)
        )

        # Resolve the effective configuration:
        # Room override -> Floor override -> Building default.
        if locked_room.bed_configuration_override_id:
            configuration_id = (
                locked_room.bed_configuration_override_id
            )
        elif floor.bed_configuration_override_id:
            configuration_id = (
                floor.bed_configuration_override_id
            )
        else:
            configuration_id = (
                floor.building.default_bed_configuration_id
            )

        configuration = None

        if configuration_id is not None:
            try:
                configuration = get_locked_instance(
                    BedConfiguration,
                    configuration_id,
                    mode="shared",
                )
            except BedConfiguration.DoesNotExist as exc:
                raise NotFoundError(
                    "The room's effective bed configuration "
                    "could not be found."
                ) from exc

        return locked_room, floor, configuration

    @staticmethod
    def _get_locked_building(building_id):
        """Acquire a shared lock on the room's parent building."""

        try:
            return get_locked_instance(
                Building,
                building_id,
                mode="shared",
            )
        except Building.DoesNotExist as exc:
            raise NotFoundError(
                "The room's building could not be found."
            ) from exc

    @staticmethod
    def _get_locked_floor(floor_id):
        """Acquire a shared lock on the room's parent floor."""

        try:
            return get_locked_instance(
                Floor,
                floor_id,
                mode="shared",
            )
        except Floor.DoesNotExist as exc:
            raise NotFoundError(
                "The room's floor could not be found."
            ) from exc

    @staticmethod
    def _get_locked_bed(bed: Bed):
        """
        Lock the bed's parent hierarchy before locking the bed itself.
        """

        try:
            bed_reference = Bed.objects.values("room_id").get(
                pk=bed.pk
            )
        except Bed.DoesNotExist as exc:
            raise NotFoundError(
                "The requested bed could not be found."
            ) from exc

        room, floor, configuration = BedService._get_locked_room(
            Room(pk=bed_reference["room_id"])
        )

        try:
            locked_bed = get_locked_instance(
                Bed,
                bed.pk,
                mode="exclusive",
            )
        except Bed.DoesNotExist as exc:
            raise NotFoundError(
                "The requested bed could not be found."
            ) from exc

        if locked_bed.room_id != room.pk:
            raise ConflictError(
                "The bed's room changed during the operation. "
                "Please retry."
            )

        return locked_bed, room, floor, configuration

    # ------------------------------------------------------------------
    # CONFIGURATION AND CAPACITY
    # ------------------------------------------------------------------

    @staticmethod
    def _validate_configuration(
        configuration: BedConfiguration | None,
    ) -> None:
        """Require an active effective bed configuration."""

        if configuration is None:
            raise ValidationError(
                "The room has no effective bed configuration."
            )

        if not configuration.is_active:
            raise ValidationError(
                "The room's effective bed configuration is inactive."
            )

    @staticmethod
    def _validate_floor_operational(floor: Floor) -> None:
        """Prevent bed creation on floors that cannot accept operations."""

        if floor.status != Floor.FloorStatus.ACTIVE or not floor.building.is_active:
            raise ConflictError(
                "Beds can only be created on an active floor in an active building."
            )

    @staticmethod
    def _validate_position(position: int, configuration) -> None:
        """Validate a position against the configured bed capacity."""

        if (
            not isinstance(position, int)
            or isinstance(position, bool)
        ):
            raise ValidationError(
                "Bed position must be a valid whole number."
            )

        if position < 1:
            raise ValidationError(
                "Bed position must be at least 1."
            )

        if position > configuration.bed_count:
            raise ValidationError(
                "Bed position exceeds the room's configured "
                "bed capacity."
            )

    @staticmethod
    def _next_bed_position(room: Room, configuration) -> int:
        """
        Return the lowest unused position within the room's capacity.

        The caller must already hold the room's exclusive lock. This
        prevents concurrent service operations from allocating the same
        position in that room.
        """

        BedService._validate_configuration(configuration)

        existing_positions = set(
            Bed.objects.filter(room=room).values_list(
                "position",
                flat=True,
            )
        )

        for position in range(1, configuration.bed_count + 1):
            if position not in existing_positions:
                return position

        raise ConflictError(
            "This room has reached its configured bed capacity."
        )

    # ------------------------------------------------------------------
    # PERSISTENCE
    # ------------------------------------------------------------------

    @staticmethod
    def _save_bed(bed: Bed) -> Bed:
        """
        Validate and persist a bed.

        A nested transaction creates a savepoint so that a database
        constraint failure does not leave the caller's outer transaction
        unusable.
        """

        try:
            with transaction.atomic():
                bed.full_clean()
                bed.save()

        except DjangoValidationError as exc:
            raise ValidationError(
                "; ".join(exc.messages)
            ) from exc

        except IntegrityError as exc:
            raise ConflictError(
                "The bed could not be saved because its position "
                "conflicts with an existing record."
            ) from exc

        return bed

    # ------------------------------------------------------------------
    # BED CREATION
    # ------------------------------------------------------------------

    @staticmethod
    @transaction.atomic
    def create_bed(*, actor, room) -> Bed:
        """
        Create one bed at the lowest unused position.

        Position allocation and persistence happen while the room's
        exclusive lock is held.
        """

        locked_room, floor, configuration = (
            BedService._get_locked_room(room)
        )

        if not AccommodationPolicy.can_create_bed(
            actor,
            locked_room,
        ):
            raise PermissionDenied(
                "You do not have permission to create beds "
                "in this room."
            )

        BedService._validate_configuration(configuration)
        BedService._validate_floor_operational(floor)

        position = BedService._next_bed_position(
            locked_room,
            configuration,
        )

        bed = Bed(
            room=locked_room,
            position=position,
            status=Bed.Status.AVAILABLE,
        )

        bed = BedService._save_bed(bed)
        record("inventory.bed_created", bed, actor=actor, building=bed.room.floor.building)
        return bed

    @staticmethod
    @transaction.atomic
    def generate_beds(*, actor, room) -> list[Bed]:
        """
        Generate all missing physical beds for a room.

        This operation is idempotent:
        - Existing beds are preserved.
        - Existing bed statuses are not changed.
        - Only missing positions are created.
        - Existing positions beyond the configured capacity cause
          the operation to fail rather than silently deleting records.

        The method is intended to be called by RoomService during room
        creation, but can also be used to fill missing beds later.
        """

        locked_room, floor, configuration = (
            BedService._get_locked_room(room)
        )

        if not AccommodationPolicy.can_create_bed(
            actor,
            locked_room,
        ):
            raise PermissionDenied(
                "You do not have permission to generate beds "
                "in this room."
            )

        BedService._validate_configuration(configuration)
        BedService._validate_floor_operational(floor)

        room_beds = Bed.objects.filter(room=locked_room)

        if beds_requiring_valid_position(room_beds).filter(
            position__gt=configuration.bed_count,
        ).exists():
            raise ConflictError(
                "This room has bed positions beyond its configured capacity. "
                "Resolve the existing beds before generating additional beds."
            )

        # Retired rows still own their unique room and position. The room
        # expansion workflow can restore those rows when capacity increases.
        existing_positions = set(
            room_beds.values_list("position", flat=True)
        )

        created_beds = []

        for position in range(1, configuration.bed_count + 1):
            if position in existing_positions:
                continue

            bed = Bed(
                room=locked_room,
                position=position,
                status=Bed.Status.AVAILABLE,
            )

            created_beds.append(
                BedService._save_bed(bed)
            )

        if created_beds:
            record("inventory.beds_generated", locked_room, actor=actor, building=floor.building,
                   context={"count": len(created_beds)})
        return created_beds

    # ------------------------------------------------------------------
    # BED POSITION
    # ------------------------------------------------------------------

    @staticmethod
    @transaction.atomic
    def update_bed_position(*, actor, bed, position) -> Bed:
        """Change a bed's physical position within its current room."""

        locked_bed, room, floor, configuration = (
            BedService._get_locked_bed(bed)
        )

        if not AccommodationPolicy.can_change_bed_position(
            actor,
            locked_bed,
        ):
            raise PermissionDenied(
                "You do not have permission to change this "
                "bed's physical position."
            )

        BedService._validate_configuration(configuration)
        BedService._validate_position(position, configuration)

        duplicate_exists = (
            Bed.objects
            .filter(room=room, position=position)
            .exclude(pk=locked_bed.pk)
            .exists()
        )

        if duplicate_exists:
            raise ConflictError(
                f"Bed position {position} already exists "
                "in this room."
            )

        locked_bed.position = position

        locked_bed = BedService._save_bed(locked_bed)
        record("inventory.bed_moved", locked_bed, actor=actor, building=locked_bed.room.floor.building)
        return locked_bed

    # ------------------------------------------------------------------
    # BED STATUS
    # ------------------------------------------------------------------

    @staticmethod
    def _change_status(*, actor, bed, new_status) -> Bed:
        """Change a bed's status while its room and bed locks are held."""
        locked_bed, _, _, _ = BedService._get_locked_bed(bed)

        if not AccommodationPolicy.can_manage_bed_operations(actor, locked_bed):
            raise PermissionDenied(
                "You do not have permission to change this bed's status."
            )

        if locked_bed.status == Bed.Status.RETIRED:
            raise ValidationError("Retired beds can only return through room reconfiguration.")

        unavailable_statuses = {
            Bed.Status.MAINTENANCE,
            Bed.Status.OUT_OF_SERVICE,
            Bed.Status.RETIRED,
        }

        # Allocation takes the same room lock before it can reserve the bed.
        # Check commitments here, while both locks are still held.
        if new_status in unavailable_statuses and beds_with_housing_commitments(
            bed_ids=(locked_bed.pk,),
        ):
            raise ConflictError(
                "This bed has a reservation, checked-in stay, or open booking hold. "
                "Resolve the commitment before making the bed unavailable."
            )

        locked_bed.status = new_status
        locked_bed = BedService._save_bed(locked_bed)
        record("inventory.bed_status_changed", locked_bed, actor=actor, building=locked_bed.room.floor.building)
        return locked_bed

    @staticmethod
    @transaction.atomic
    def set_available(*, actor, bed) -> Bed:
        """Make a bed available unless it is out of service."""

        locked_bed, room, floor, configuration = (
            BedService._get_locked_bed(bed)
        )

        if not AccommodationPolicy.can_manage_bed_operations(
            actor,
            locked_bed,
        ):
            raise PermissionDenied(
                "You do not have permission to change this bed's status."
            )

        if locked_bed.status in {Bed.Status.OUT_OF_SERVICE, Bed.Status.RETIRED}:
            raise ValidationError(
                "An out-of-service bed must be restored before "
                "it can become available."
            )

        locked_bed.status = Bed.Status.AVAILABLE

        locked_bed = BedService._save_bed(locked_bed)
        record("inventory.set_available", locked_bed, actor=actor, building=locked_bed.room.floor.building)
        return locked_bed

    @staticmethod
    @transaction.atomic
    def set_maintenance(*, actor, bed) -> Bed:
        """Place a bed into maintenance."""

        return BedService._change_status(
            actor=actor,
            bed=bed,
            new_status=Bed.Status.MAINTENANCE,
        )

    @staticmethod
    @transaction.atomic
    def set_out_of_service(*, actor, bed) -> Bed:
        """Take an uncommitted bed out of service."""
        return BedService._change_status(
            actor=actor,
            bed=bed,
            new_status=Bed.Status.OUT_OF_SERVICE,
        )

    @staticmethod
    @transaction.atomic
    def restore_bed(*, actor, bed) -> Bed:
        """Restore an out-of-service bed to available status."""

        locked_bed, room, floor, configuration = (
            BedService._get_locked_bed(bed)
        )

        if not AccommodationPolicy.can_manage_bed_operations(
            actor,
            locked_bed,
        ):
            raise PermissionDenied(
                "You do not have permission to change this bed's status."
            )

        if locked_bed.status != Bed.Status.OUT_OF_SERVICE:
            raise ValidationError(
                "Only out-of-service beds can be restored."
            )

        locked_bed.status = Bed.Status.AVAILABLE

        locked_bed = BedService._save_bed(locked_bed)
        record("inventory.restore_bed", locked_bed, actor=actor, building=locked_bed.room.floor.building)
        return locked_bed
