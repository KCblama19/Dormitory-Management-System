from django import forms
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied as HttpForbidden
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from apps.accommodations.models import Bed, BedConfiguration, Building, Campus, Floor, Room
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

    def get(self, request, *args, **kwargs):
        records = self.records()
        actor = request.user
        fields = {}
        if self.parent_field:
            if self.parent_model is University:
                parents = University.objects.all()
            elif self.parent_model is Campus and not Policy.can_view_campuses(actor):
                parents = None
            else:
                parents = scoped_records(self.parent_model, actor)
            if parents is not None:
                fields[self.parent_field] = forms.ModelChoiceField(
                    queryset=parents, required=False,
                    label=self.parent_model._meta.verbose_name.capitalize(),
                )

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
        if self.search_fields:
            fields["q"] = forms.CharField(label="Search", required=False, max_length=120)

        filters = forms.Form(request.GET or None)
        filters.fields.update(fields)
        for field in filters.fields.values():
            css_class = "form-select" if isinstance(field.widget, forms.Select) else "form-control"
            field.widget.attrs["class"] = css_class

        parent = None
        if filters.is_bound:
            if filters.is_valid():
                parent = filters.cleaned_data.get(self.parent_field)
                if parent:
                    records = records.filter(**{self.parent_field: parent})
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

        page = Paginator(records.order_by(*self.model._meta.ordering, "pk"), 25).get_page(
            request.GET.get("page")
        )
        return render(request, "accommodation/directory.html", {
            "title": self.plural, "create_url": create_url, "label": self.label,
            "filters": filters, "page_obj": page, "route": self.route,
            "detail_route": f"accommodation:{self.route}-detail",
            "parent": parent,
        })


class RecordFormView(HierarchyView):
    title = None
    form_class = forms.Form
    policy = None
    service = None
    parent_field = None
    record_arg = None
    description = ""
    submit_label = "Save changes"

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
        kwargs = {"data": data}
        if self.obj is not None and issubclass(self.form_class, forms.ModelForm):
            kwargs["instance"] = self.obj
        form = self.form_class(**kwargs)
        if self.parent_field:
            field = form.fields[self.parent_field]
            field.queryset = self.parent_choices(field.queryset)
            raw_parent = self.request.GET.get(self.parent_field, "")
            if raw_parent.isascii() and raw_parent.isdecimal() and len(raw_parent) <= 18:
                self.parent = field.queryset.filter(pk=int(raw_parent)).first()
                if self.parent and data is None:
                    form.initial[self.parent_field] = self.parent.pk
        return form

    def parent_choices(self, queryset):
        return queryset

    def render_form(self, form, **extra):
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
        return render(self.request, "accommodation/form.html", {
            "title": self.title, "description": self.description,
            "form": form, "record": self.obj, "cancel_url": cancel_url,
            "submit_label": self.submit_label,
            **extra,
        })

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
        return redirect(self.url("detail", obj))
