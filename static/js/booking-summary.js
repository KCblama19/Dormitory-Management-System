(() => {
    const search = document.querySelector("[data-booking-discovery]");
    if (!search) return;
    const help = document.getElementById("room-filter-help");
    if (help) {
        help.hidden = false;
        search.setAttribute("aria-describedby", help.id);
    }

    function applyFilters() {
        if (search.matches(":valid")) search.requestSubmit();
    }

    const date = search.elements.planned_check_in;
    let pendingDate = false;
    search.addEventListener("change", event => {
        const field = event.target;
        if (field.matches("select")) {
            applyFilters();
        } else if (field === date) {
            // Allow manual editing to finish before navigating. Calendar selection
            // dispatches change after returning focus to its own trigger.
            pendingDate = field === document.activeElement;
            if (!pendingDate) applyFilters();
        }
    });
    search.addEventListener("focusout", event => {
        if (!pendingDate) return;
        const dateField = date.closest(".dms-date-field") || date;
        if (!dateField.contains(event.target) || dateField.contains(event.relatedTarget)) return;
        pendingDate = false;
        if (!event.relatedTarget?.closest('button[type="submit"], a')) applyFilters();
    });
})();

(() => {
    const summary = document.querySelector(".booking-summary");
    const header = document.querySelector(".dms-workspace-header");
    if (!summary || !header || !window.ResizeObserver) return;

    const adjustPosition = () => {
        const headerHeight = header.offsetHeight;
        summary.style.setProperty("--booking-header-height", `${headerHeight}px`);
        const availableHeight = window.innerHeight - headerHeight - 40;
        summary.toggleAttribute("data-fits-viewport", summary.offsetHeight <= availableHeight);
    };
    const observer = new ResizeObserver(adjustPosition);
    observer.observe(summary);
    observer.observe(header);
    window.addEventListener("resize", adjustPosition);
    adjustPosition();
})();

(() => {
    const picker = document.querySelector("[data-booking-picker]");
    if (!picker) return;
    const list = picker.querySelector("#booking-bed-list");
    const map = picker.querySelector("#booking-bed-map");
    const selects = [...list.querySelectorAll("select")];
    if (!selects.length) return;
    const toggles = [...picker.querySelectorAll("[data-booking-view]")];
    const tiles = [...map.querySelectorAll("[data-booking-bed]:not(:disabled)")];
    const participant = map.querySelector("#booking-active-participant");
    const progress = picker.querySelector("[data-booking-progress]");
    const mapping = picker.querySelector("[data-booking-mapping]");

    selects.forEach((field, index) => {
        const label = field.labels[0].textContent.trim().replace(/^Bed for |:$/g, "");
        participant.add(new Option(label, index));
    });

    const render = () => {
        const active = selects[participant.selectedIndex];
        const chosen = new Set(selects.map(field => field.value).filter(Boolean));
        selects.forEach(field => {
            [...field.options].forEach(option => {
                option.disabled = Boolean(option.value && option.value !== field.value && chosen.has(option.value));
            });
        });
        tiles.forEach(tile => {
            const value = tile.dataset.bookingBed;
            const selected = active.value === value;
            const taken = !selected && chosen.has(value);
            tile.setAttribute("aria-pressed", String(selected));
            tile.setAttribute("aria-disabled", String(taken));
            tile.querySelector("[data-bed-state]").textContent =
                selected ? "Selected" : taken ? "Selected for a roommate" : "Available";
            tile.querySelector("i").className = selected || taken ? "bi bi-check-circle-fill" : "bi bi-check";
        });
        progress.textContent = `${chosen.size} of ${selects.length} beds selected`;
        mapping.replaceChildren(...selects.map((field, index) => {
            const row = document.createElement("li");
            const bed = field.value ? field.selectedOptions[0].text : "Choose a bed";
            row.textContent = `${participant.options[index].text} · ${bed}`;
            return row;
        }));
    };

    const show = (view) => {
        list.hidden = view !== "list";
        map.hidden = view !== "map";
        toggles.forEach(button => button.setAttribute("aria-pressed", String(button.dataset.bookingView === view)));
    };
    toggles.forEach(button => button.addEventListener("click", () => show(button.dataset.bookingView)));
    participant.addEventListener("change", render);
    selects.forEach(field => field.addEventListener("change", render));
    list.addEventListener("invalid", () => show("list"), true);
    tiles.forEach(tile => tile.addEventListener("click", () => {
        const active = selects[participant.selectedIndex];
        if (tile.getAttribute("aria-disabled") === "true") return;
        const option = [...active.options].find(choice => choice.value === tile.dataset.bookingBed);
        if (!option || option.disabled) return;
        active.value = active.value === option.value ? "" : option.value;
        render();
    }));
    picker.querySelector("[data-booking-views]").hidden = false;
    progress.hidden = false;
    render();
})();
