(() => {
    const initialized = new WeakSet();

    function initialize(panel) {
        if (initialized.has(panel)) return;
        initialized.add(panel);

        const form = panel.closest("form");
        const field = name => form.elements.namedItem(panel.dataset.prefix ? `${panel.dataset.prefix}-${name}` : name);
        const [country, region, place, province, city, timezone, university] =
            ["country", "region_id", "place_id", "province", "city", "timezone", "university"].map(field);
        const status = panel.querySelector("[data-location-status]");
        const accept = panel.querySelector("[data-use-suggested-timezone]");
        panel.closest(".modal")?.addEventListener("hidden.bs.modal", () => request?.abort(), {once: true});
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

        function renderPlaces(selected) {
            const term = citySearch.value.trim().toLocaleLowerCase();
            const rows = data.places
                .filter(([id, name, ascii]) => id === selected || [name, ascii].some(
                    label => label.toLocaleLowerCase().includes(term)
                ))
                .map(([id, name]) => [id, name]);
            options(place, [["", "Select a city/locality"], ...rows, ["other", "Other / Not listed"]], selected);
        }

        function updateZoneContext() {
            const localZone = data.places.find(row => row[0] === place.value)?.[3];
            timezone.dispatchEvent(new CustomEvent("timezone:context", {
                detail: {
                    preferred: [localZone, accept.dataset.zone, ...data.zones],
                    localities: data.places,
                },
            }));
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
            updateZoneContext();
        }

        async function load(preserve) {
            request?.abort();
            const lookup = new AbortController();
            request = lookup;
            const params = new URLSearchParams({
                country: country.value,
                region: region.value,
                university: university?.value || panel.dataset.editUniversity || "",
            });
            status.textContent = "Loading location options…";
            accept.hidden = true;
            try {
                const response = await fetch(`${panel.dataset.url}?${params}`, {signal: lookup.signal});
                if (!response.ok) throw new Error("Location lookup failed");
                const payload = await response.json();
                if (lookup.signal.aborted || request !== lookup) return;
                data = payload;
                options(region, [
                    ["", "Select a region"], ...data.regions,
                    ["other", "Other / Not listed"], ["none", "Not applicable"],
                ], preserve ? region.value : "");
                renderPlaces(preserve ? place.value : "");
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
        timezone.addEventListener("change", suggest);
        accept.addEventListener("click", () => {
            const zone = accept.dataset.zone;
            timezone.value = zone;
            timezone.dispatchEvent(new Event("change", {bubbles: true}));
            (document.getElementById(timezone.id + "-trigger") || timezone).focus();
        });
        manualFields();
        load(true);
    }

    const scan = root => root.querySelectorAll("[data-campus-location]").forEach(initialize);
    scan(document);
    document.addEventListener("shown.bs.modal", event => scan(event.target));
})();
