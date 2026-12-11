(() => {
    const panel = document.querySelector("#campus-location");
    if (!panel) return;

    const form = panel.closest("form");
    const { country, region_id: region, place_id: place, province, city, timezone } = form.elements;
    const university = form.elements.university;
    const status = document.querySelector("#location-status");
    const accept = document.querySelector("#use-suggested-timezone");
    const allZones = Array.from(timezone.options, ({value, text}) => [value, text]);
    const zoneLabels = new Map(allZones);
    let data = { regions: [], places: [], zones: [], default: "" };
    let request;

    function options(select, rows, selected) {
        select.replaceChildren(...rows.map(([value, label]) => new Option(label, value)));
        select.value = selected;
        if (select.selectedIndex < 0) select.selectedIndex = 0;
    }

    function search(select, label) {
        const input = document.createElement("input");
        input.type = "search";
        input.className = "form-control mb-2";
        input.placeholder = label;
        input.setAttribute("aria-label", label);
        input.setAttribute("aria-controls", select.id);
        select.before(input);
        return input;
    }

    const citySearch = search(place, "Search listed cities/localities");
    const zoneSearch = search(timezone, "Search timezones");

    function renderPlaces(selected) {
        const term = citySearch.value.trim().toLocaleLowerCase();
        const rows = data.places
            .filter(([id, name, ascii]) => id === selected || [name, ascii].some(
                label => label.toLocaleLowerCase().includes(term)
            ))
            .map(([id, name]) => [id, name]);
        options(place, [["", "Select a city/locality"], ...rows, ["other", "Other / Not listed"]], selected);
    }

    function renderZones() {
        const candidates = new Set(data.zones);
        const term = zoneSearch.value.trim().toLocaleLowerCase();
        const current = timezone.value;
        const matches = allZones.filter(([id, name]) =>
            !id || id === current || id.toLocaleLowerCase().includes(term) ||
            name.toLocaleLowerCase().includes(term)
        );
        options(timezone, [
            ...matches.filter(([id]) => !id || candidates.has(id)),
            ...matches.filter(([id]) => id && !candidates.has(id)),
        ], current);
    }

    function manualFields() {
        for (const [input, select] of [[province, region], [city, place]]) {
            const field = input.closest(".dms-form-field");
            field.hidden = select.value !== "other" && !input.value && !field.classList.contains("has-errors");
        }
    }

    function suggest() {
        const valid = new Set(allZones.map(([id]) => id));
        const localZones = [...new Set(data.places.map(row => row[3]).filter(zone => valid.has(zone)))];
        const cityZone = data.places.find(row => row[0] === place.value)?.[3];
        const compatibleZones = localZones.length ? localZones : data.zones;
        const universityDefault = data.default && (
            !country.value || compatibleZones.includes(data.default)
        ) ? data.default : "";
        const suggestion = (valid.has(cityZone) && cityZone) ||
            (localZones.length === 1 && localZones[0]) ||
            (data.zones.length === 1 && data.zones[0]) || universityDefault;
        accept.hidden = !suggestion || suggestion === timezone.value;
        accept.dataset.zone = suggestion || "";
        accept.textContent = suggestion ? `Use suggested timezone ${zoneLabels.get(suggestion) || "for this location"}` : "";
    }

    async function load(preserve) {
        request?.abort();
        request = new AbortController();
        const params = new URLSearchParams({
            country: country.value,
            region: region.value,
            university: university?.value || panel.dataset.editUniversity || "",
        });
        status.textContent = "Loading location options…";
        accept.hidden = true;
        try {
            const response = await fetch(`${panel.dataset.url}?${params}`, {signal: request.signal});
            if (!response.ok) throw new Error("Location lookup failed");
            data = await response.json();
            options(region, [
                ["", "Select a region"], ...data.regions,
                ["other", "Other / Not listed"], ["none", "Not applicable"],
            ], preserve ? region.value : "");
            renderPlaces(preserve ? place.value : "");
            renderZones();
            status.textContent = country.value && (!data.regions.length || (region.value && !data.places.length))
                ? "Choose Other / Not listed to enter missing names."
                : "";
            suggest();
        } catch (error) {
            if (error.name !== "AbortError") {
                status.textContent = "Location choices could not be loaded. Choose Other / Not listed to enter names.";
            }
        }
        manualFields();
    }

    country.addEventListener("change", () => {
        province.value = city.value = citySearch.value = "";
        options(region, [
            ["", "Select a region"], ["other", "Other / Not listed"], ["none", "Not applicable"],
        ], "");
        data.places = [];
        renderPlaces("");
        load(false);
    });
    region.addEventListener("change", () => {
        if (region.value !== "other") province.value = "";
        city.value = citySearch.value = "";
        data.places = [];
        renderPlaces("");
        load(true);
    });
    place.addEventListener("change", () => {
        if (place.value !== "other") city.value = "";
        manualFields();
        suggest();
    });
    university?.addEventListener("change", () => load(true));
    citySearch.addEventListener("input", () => renderPlaces(place.value));
    zoneSearch.addEventListener("input", renderZones);
    timezone.addEventListener("change", suggest);
    accept.addEventListener("click", () => {
        const zone = accept.dataset.zone;
        zoneSearch.value = "";
        renderZones();
        timezone.value = zone;
        timezone.focus();
        suggest();
    });
    manualFields();
    load(true);
})();
