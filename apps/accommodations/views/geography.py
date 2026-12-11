from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.views.decorators.http import require_GET
from django_countries import countries

from apps.accommodations.geography import country_timezones, places_for_region, region_choices
from apps.core.policies import AccommodationPolicy as Policy
from apps.university.models import University


@login_required(login_url="accounts:login")
@require_GET
def campus_locations(request):
    if not Policy.can_create_campus(request.user):
        raise PermissionDenied
    country = request.GET.get("country", "")
    region = request.GET.get("region", "")
    if country and country not in countries:
        return JsonResponse({"error": "Select a valid country."}, status=400)
    university_id = request.GET.get("university", "")
    default = ""
    if university_id.isascii() and university_id.isdecimal() and len(university_id) <= 18:
        default = (
            University.objects.filter(pk=int(university_id))
            .values_list("default_timezone", flat=True).first() or ""
        )
    return JsonResponse({
        "regions": region_choices(country),
        "places": places_for_region(country, region),
        "zones": country_timezones().get(country, []),
        "default": default,
    })
