"""Database dependency inspection for protected identity removal."""

from collections.abc import Iterable

from django.db.models import Field, Model


def get_identity_references(
    instance: Model,
    *,
    exclude_fields: Iterable[Field] = (),
) -> list[str]:
    """
    Identify persisted records referencing an institutional identity.

    Inspect reverse foreign keys and one-to-one relationships,
    including hidden many-to-many intermediary relationships.

    References count as dependencies regardless of whether Django
    would protect, cascade, or clear them during deletion.

    This function performs inspection only. Callers are responsible
    for authorization, transactions and appropriate database locks.
    """

    excluded = set(exclude_fields)
    references = set()

    for relation in instance._meta.get_fields(include_hidden=True):

        if not (
            relation.auto_created
            and not relation.concrete
            and (
                relation.one_to_many
                or relation.one_to_one
            )
        ):
            continue

        field = relation.field

        if field in excluded:
            continue

        related_model = relation.related_model

        target_value = field.target_field.value_from_object(
            instance,
        )

        # The base manager prevents a filtered default manager
        # from hiding inactive or historical dependencies.
        exists = related_model._base_manager.filter(
            **{field.attname: target_value},
        ).exists()

        if exists:
            references.add(
                f"{related_model._meta.verbose_name_plural.capitalize()}"
                f" ({field.verbose_name})"
            )

    return sorted(references)