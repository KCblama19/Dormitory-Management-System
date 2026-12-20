from copy import copy
from urllib.parse import urlsplit

from django import forms
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied as HttpForbidden
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404, QueryDict
from django.shortcuts import get_object_or_404, redirect
from django.template.loader import render_to_string
from django.template.response import TemplateResponse
from django.urls import resolve, reverse
from django.utils.cache import add_never_cache_headers, patch_vary_headers
from django.views import View

from apps.accommodations.inventory import bed_inventory
from apps.accommodations.models import Bed, BedConfiguration, Building, Campus, Floor, Room
from apps.accommodations.presentation import hierarchy_choice_labels
from apps.core.exceptions import ConflictError, NotFoundError, PermissionDenied, ValidationError
from apps.core.policies.accommodation_policy import AccommodationPolicy as Policy
from apps.university.models import University


def building_scope(actor):
    if Policy.is_global_admin(actor):
        return Building.objects.all()
    building = Policy.managed_building(actor)
    if not Policy.can_view_building(actor, building):
        raise HttpForbidden
    return Building.objects.filter(pk=building.pk)


def scoped_records(model, actor):
    if model is Campus:
        if not Policy.can_view_campuses(actor):
            raise HttpForbidden
        return Campus.objects.select_related("university")
    if model is BedConfiguration:
        if not Policy.can_view_bed_configurations(actor):
            raise HttpForbidden
        return BedConfiguration.objects.all()

    buildings = building_scope(actor)
    if model is Building:
        return buildings.select_related("campus__university", "default_bed_configuration")
    if model is Floor:
        return Floor.objects.filter(building__in=buildings).select_related(
            "building__campus__university", "building__default_bed_configuration",
            "bed_configuration_override",
        )
    if model is Room:
        return Room.objects.filter(floor__building__in=buildings).select_related(
            "floor__building__campus__university",
            "floor__building__default_bed_configuration",
            "floor__bed_configuration_override", "bed_configuration_override",
        )
    if model is Bed:
        return Bed.objects.filter(room__floor__building__in=buildings).with_hierarchy()
    raise ValueError(f"Unsupported accommodation model: {model}")


def directory_records(records, model):
    if model is Bed:
        return bed_inventory(records)
    if model is Room:
        return records.annotate(physical_bed_count=Count(
            "beds", filter=~Q(beds__status=Bed.Status.RETIRED),
        ))
    if model is Building:
        return records.annotate(physical_bed_count=Count(
            "floors__rooms__beds", filter=~Q(floors__rooms__beds__status=Bed.Status.RETIRED),
        ))
    return records


EDIT_ACTIONS = {
    Campus: ("update", Policy.can_update_campus),
    Building: ("update", Policy.can_update_building),
    Floor: ("update", Policy.can_update_floor),
    Bed: ("update-position", Policy.can_change_bed_position),
    BedConfiguration: ("update", Policy.can_update_bed_configuration),
}

SEARCH_PLACEHOLDERS = {
    Campus: "Search by campus name, code or city",
    Building: "Search by building name, code or number",
    Floor: "Search by floor number",
    Room: "Search by room position or building code",
    Bed: "Search by bed position or building code",
    BedConfiguration: "Search by configuration name",
}


class HierarchyView(LoginRequiredMixin, View):
    login_url = "accounts:login"
    model = None
    route = None
    label = None
    plural = None

    def records(self):
        return scoped_records(self.model, self.request.user)

    def record(self):
        return get_object_or_404(self.records(), pk=self.kwargs["pk"])

    def url(self, action, obj=None):
        args = [obj.pk] if obj is not None else None
        return reverse(f"accommodation:{self.route}-{action}", args=args)


class DirectoryView(HierarchyView):
    parent_field = None
    parent_model = None
    search_fields = ()
    create_policy = None

    def inventory_filters(self):
        actor = self.request.user
        selected = {}
        fields = {}
        for name, model, ancestors in (
            ("campus", Campus, {}),
            ("building", Building, {"campus": "campus"}),
            ("floor", Floor, {"building": "building"}),
            ("room", Room, {"building": "floor__building", "floor": "floor"}),
        ):
            if name == "campus" and (self.model is not Floor or not Policy.is_global_admin(actor)):
                continue
            if name == "building" and not Policy.is_global_admin(actor):
                if self.model is Floor:
                    break
                continue
            records = scoped_records(model, actor).filter(**{
                path: selected[parent] for parent, path in ancestors.items() if parent in selected
            })
            field = forms.ModelChoiceField(
                queryset=records, required=False, label=model._meta.verbose_name.capitalize(),
                empty_label=f"All {model._meta.verbose_name_plural.lower()}",
                widget=forms.Select(attrs={"data-filter-parent": " ".join(ancestors)}),
            )
            hierarchy_choice_labels(field)
            fields[name] = field
            value = self.request.GET.get(name, "")
            if value.isascii() and value.isdecimal() and len(value) <= 18:
                selected[name] = int(value)
            if name == self.parent_field:
                break
        return fields

    def get(self, request, *args, **kwargs):
        records = self.records()
        actor = request.user
        fields = {}
        if self.model in {Floor, Room, Bed}:
            fields.update(self.inventory_filters())
        elif self.parent_field:
            if self.parent_model is University:
                parents = University.objects.all()
            elif self.parent_model is Campus and not Policy.can_view_campuses(actor):
                parents = None
            else:
                parents = scoped_records(self.parent_model, actor)
            if parents is not None:
                field = forms.ModelChoiceField(
                    queryset=parents, required=False, empty_label=f"All {self.parent_model._meta.verbose_name_plural.lower()}",
                    label=self.parent_model._meta.verbose_name.capitalize(),
                )
                hierarchy_choice_labels(field)
                fields[self.parent_field] = field

        status_choices = ()
        if self.model is Floor:
            status_choices = Floor.FloorStatus.choices
        elif self.model is Bed:
            status_choices = Bed.Status.choices
        elif self.model is not Room:
            status_choices = (("active", "Active"), ("inactive", "Inactive"))

        if status_choices:
            fields["status"] = forms.ChoiceField(
                choices=[("", "All statuses"), *status_choices], required=False,
            )
        if self.model is Bed:
            fields["commitment"] = forms.ChoiceField(
                choices=[("", "All commitments"), ("occupied", "Occupied"),
                         ("reserved", "Reserved"), ("held", "Held")],
                required=False,
            )
        if self.search_fields:
            fields["q"] = forms.CharField(
                label="Search", required=False, max_length=120,
                widget=forms.TextInput(attrs={"placeholder": SEARCH_PLACEHOLDERS[self.model]}),
            )

        filters = forms.Form(request.GET)
        filters.fields.update(fields)
        for field in filters.fields.values():
            css_class = "form-select" if isinstance(field.widget, forms.Select) else "form-control"
            field.widget.attrs["class"] = css_class

        parent = Policy.managed_building(actor) if self.model is Floor and "building" not in fields else None
        if filters.is_bound:
            if filters.is_valid():
                parent = filters.cleaned_data.get(self.parent_field) or parent
                if parent:
                    records = records.filter(**{self.parent_field: parent})
                if self.model is Floor and (campus := filters.cleaned_data.get("campus")):
                    records = records.filter(building__campus=campus)
                if self.model in {Room, Bed}:
                    floor_path = "floor" if self.model is Room else "room__floor"
                    if building := filters.cleaned_data.get("building"):
                        records = records.filter(**{f"{floor_path}__building": building})
                    if self.model is Bed and (floor := filters.cleaned_data.get("floor")):
                        records = records.filter(room__floor=floor)
                status = filters.cleaned_data.get("status")
                if status in {"active", "inactive"}:
                    records = records.filter(is_active=status == "active")
                elif status:
                    records = records.filter(status=status)
                query = filters.cleaned_data.get("q")
                if query:
                    records = records.filter(Q(
                        *(Q(**{f"{field}__icontains": query}) for field in self.search_fields),
                        _connector=Q.OR,
                    ))
            else:
                records = records.none()

        can_create = self.create_policy(actor) if self.create_policy else (
            Policy.is_global_admin(actor) or Policy.is_building_manager(actor)
        )
        create_url = self.url("create") if can_create else None
        if create_url and parent:
            create_url += f"?{self.parent_field}={parent.pk}"

        records = directory_records(records, self.model)
        if self.model is Bed and not filters.errors:
            if commitment := filters.cleaned_data.get("commitment"):
                records = records.filter(**{commitment: True})
        page = Paginator(records.order_by(*self.model._meta.ordering, "pk"), 25).get_page(
            request.GET.get("page")
        )
        if self.model in EDIT_ACTIONS:
            action, policy = EDIT_ACTIONS[self.model]
            for obj in page:
                if policy(actor, obj) and (self.model is not Bed or obj.status != Bed.Status.RETIRED):
                    obj.edit_url = self.url(action, obj)

        parent_url = parent_label = None
        if parent:
            parent_field = fields.get(self.parent_field)
            parent_label = parent_field.label_from_instance(parent) if parent_field else parent.name
            parent_url = (
                reverse("university:university-list") if self.parent_model is University
                else reverse(f"accommodation:{self.parent_field}-detail", args=[parent.pk])
            )
        inventory_url = inventory_table_url = None
        if self.model in {Room, Bed}:
            values = filters.cleaned_data
            room = values.get("room")
            floor = room.floor if room else values.get("floor")
            if floor:
                query = {"view": "grid"}
                if values.get("q"):
                    query.update(q=values["q"], match=self.route)
                if room:
                    query["room"] = room.pk
                if self.model is Bed:
                    query.update({
                        key: value for key, value in (
                            ("condition", values.get("status")),
                            ("commitment", values.get("commitment")),
                        ) if value
                    })
                inventory_url = reverse("accommodation:floor-detail", args=[floor.pk], query=query)
                inventory_table_url = reverse(
                    "accommodation:floor-detail", args=[floor.pk], query={**query, "view": "table"},
                )
            else:
                building = values.get("building")
                inventory_url = reverse(
                    "accommodation:floor-list", query={"building": building.pk} if building else None,
                )
        return TemplateResponse(request, "accommodation/directory.html", {
            "title": self.plural, "create_url": create_url, "label": self.label,
            "filters": filters, "page_obj": page, "route": self.route,
            "detail_route": f"accommodation:{self.route}-detail",
            "parent": parent, "parent_url": parent_url, "parent_label": parent_label,
            "can_view_campuses": Policy.can_view_campuses(actor),
            "inventory_url": inventory_url,
            "inventory_table_url": inventory_table_url,
            "filtered": any(request.GET.get(name) for name in fields),
        })


class RecordFormView(HierarchyView):
    title = None
    form_class = forms.Form
    policy = None
    service = None
    parent_field = None
    record_arg = None
    description = ""
    submit_label = "Save"
    dialog_enabled = False
    dialog_fields = "accommodation/form_fields.html"
    create_detail = False

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.obj = self.record() if "pk" in kwargs else None
        if not self.is_authorized():
            raise HttpForbidden
        return super().dispatch(request, *args, **kwargs)

    def is_authorized(self):
        if self.policy:
            if self.obj is not None:
                return self.policy(self.request.user, self.obj)
            return self.policy(self.request.user)
        # Child creation must additionally constrain and validate its parent field.
        building_scope(self.request.user)
        return Policy.is_global_admin(self.request.user) or Policy.is_building_manager(
            self.request.user
        )

    def get_form(self, data=None):
        parent = None
        if self.parent_field:
            raw_parent = self.request.GET.get(self.parent_field, "")
            if raw_parent.isascii() and raw_parent.isdecimal() and len(raw_parent) <= 18:
                parent = int(raw_parent)
        kwargs = {"data": data}
        if parent:
            # Resolve the initial parent through the same scope used for POST validation.
            unbound = self.form_class()
            queryset = self.parent_choices(unbound.fields[self.parent_field].queryset)
            self.parent = queryset.filter(pk=parent).first()
        if self.dialog_origin() and (
            self.request.method == "POST" or self.request.headers.get("X-Workspace-Dialog") == "1"
        ):
            kwargs["prefix"] = "workspace-dialog"
        if self.obj is not None and issubclass(self.form_class, forms.ModelForm):
            kwargs["instance"] = self.obj
        form = self.form_class(**kwargs)
        if self.parent_field:
            field = form.fields[self.parent_field]
            field.queryset = self.parent_choices(field.queryset)
            if getattr(self, "parent", None) and data is None:
                form.initial[self.parent_field] = self.parent.pk
        for field in form.fields.values():
            if isinstance(field, forms.ModelChoiceField) and not isinstance(field, forms.ModelMultipleChoiceField):
                hierarchy_choice_labels(field)
        if self.parent_field:
            field = form.fields[self.parent_field]
            default_labels = {"---------", f"Select {self.parent_field.replace('_', ' ')}"}
            if field.required and field.empty_label in default_labels:
                field.empty_label = f"Select a {field.queryset.model._meta.verbose_name.lower()}"
        override = form.fields.get("bed_configuration_override")
        if override and override.empty_label == "None":
            override.empty_label = "Use inherited configuration"
        return form

    def parent_choices(self, queryset):
        return queryset

    def dialog_origin(self):
        raw = self.request.GET.get("dialog_origin", "")
        if not self.dialog_enabled or not raw.startswith("/") or len(raw) > 4096:
            return ""
        try:
            origin = urlsplit(raw)
        except ValueError:
            return ""
        allowed = {self.url("list"), self.cancel_url()}
        if origin.netloc or origin.scheme or origin.fragment or origin.path not in allowed:
            return ""
        return origin.geturl()

    def cancel_url(self):
        cancel_url = self.url("detail", self.obj) if self.obj else self.url("list")
        parent = getattr(self, "parent", None)
        if parent is not None:
            cancel_url = (
                reverse("university:university-list")
                if isinstance(parent, University)
                else reverse(
                    f"accommodation:{parent._meta.model_name}-detail", args=[parent.pk]
                )
            )
        return cancel_url

    def render_form(self, form, **extra):
        context = {
            "title": self.title, "description": self.description,
            "form": form, "record": self.obj, "cancel_url": self.cancel_url(),
            "submit_label": self.submit_label,
            **extra,
        }
        origin = self.dialog_origin()
        response = TemplateResponse(self.request, "accommodation/form.html", context)
        if origin and form.prefix:
            query = self.request.GET.copy()
            dialog_context = {
                **context, "dialog_size": "compact" if self.model is Bed else "wide",
                "dialog_fields": self.dialog_fields,
                "dialog_action": self.request.path + "?" + query.urlencode(),
            }
            if self.request.method == "GET":
                response = TemplateResponse(self.request, "includes/workspace_form_dialog.html", dialog_context)
            else:
                response = self.invalid_dialog(origin, dialog_context) or response
            add_never_cache_headers(response)
        if self.dialog_enabled:
            patch_vary_headers(response, ("X-Workspace-Dialog",))
        return response

    def invalid_dialog(self, origin, dialog_context):
        location = urlsplit(origin)
        match = resolve(location.path)
        request = copy(self.request)
        request.method = "GET"
        request.path = request.path_info = location.path
        request.GET = QueryDict(location.query)
        request.resolver_match = match
        try:
            response = match.func(request, **match.kwargs)
        except (Http404, HttpForbidden):
            return None
        if response.status_code == 200 and hasattr(response, "context_data"):
            response.context_data.update(
                workspace_form_dialog=render_to_string(
                    "includes/workspace_form_dialog.html", dialog_context, request=self.request,
                ),
                workspace_form_origin=origin,
                workspace_form_url=self.request.path,
            )
            response.status_code = 422
            return response
        return None

    def get(self, request, *args, **kwargs):
        return self.render_form(self.get_form())

    def post(self, request, *args, **kwargs):
        form = self.get_form(request.POST)
        if form.is_valid():
            try:
                return self.save(form)
            except PermissionDenied as error:
                raise HttpForbidden from error
            except NotFoundError as error:
                raise Http404 from error
            except (ConflictError, ValidationError) as error:
                form.add_error(None, error.message)
        return self.render_form(form)

    def save(self, form):
        values = dict(form.cleaned_data)
        if self.record_arg:
            values[self.record_arg] = self.obj
        obj = self.service(actor=self.request.user, **values)
        return self.success(obj)

    def success(self, obj):
        messages.success(self.request, f"{self.label.capitalize()} saved.")
        origin = None if self.create_detail else self.dialog_origin()
        return redirect(origin or self.url("detail", obj))
