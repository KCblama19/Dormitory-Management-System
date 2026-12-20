(() => {
    const read = (form, id) => JSON.parse(form.querySelector("#" + id).textContent);

    function initializeGeneration(root) {
        const summary = root.querySelector("#generation-summary");
        if (!summary || summary.dataset.initialized) return;
        summary.dataset.initialized = "true";
        const form = summary.closest("form");
        const capacities = read(form, "setup-bed-capacities");
        const floors = read(form, "generation-floors");
        const prefix = summary.dataset.formPrefix;
        const field = name => form.elements.namedItem(prefix ? prefix + "-" + name : name);
        const floorField = field("floor");
        const countField = field("count");
        const configuration = field("bed_configuration_override");

        function update() {
            const floor = floors[floorField.value];
            if (!floor) {
                countField.max = summary.dataset.roomLimit;
                countField.setCustomValidity("");
                summary.textContent = "Select a floor to estimate inventory.";
                return;
            }
            const count = countField.valueAsNumber;
            const beds = capacities[configuration.value] ?? floor.beds;
            const source = configuration.value ? "Room override" : `${floor.source} · ${floor.configuration}`;
            const slots = floor.remaining === null ? "No floor room limit" : `${floor.remaining} remaining room slots`;
            const maximum = Math.min(Number(summary.dataset.roomLimit), Math.floor(Number(summary.dataset.bedLimit) / beds), floor.remaining ?? Infinity);
            countField.max = String(maximum);
            countField.setCustomValidity(maximum === 0 ? "No rooms can be generated for this floor and configuration." : "");
            const estimate = Number.isInteger(count) && count > 0 && count <= maximum ? ` · ${count} rooms · ${count * beds} beds` : "";
            summary.textContent = `${source} · ${beds} beds per room · ${slots} · Up to ${maximum} rooms in this batch${estimate}`;
        }
        for (const control of [floorField, countField, configuration]) {
            control.addEventListener("input", update);
            control.addEventListener("change", update);
        }
        update();
    }

    initializeGeneration(document);
    document.addEventListener("shown.bs.modal", event => initializeGeneration(event.target));

    const summary = document.querySelector("#setup-summary");
    if (!summary) return;
    const form = summary.closest("form");
    const fields = form.elements;
    const configuration = fields.bed_configuration_override;
    const capacities = read(form, "setup-bed-capacities");
    const limits = read(form, "setup-limits");
    const {floor_count: floors, max_rooms_per_floor: maximum, rooms_per_floor: rooms} = fields;
    let followMaximum = rooms.value === maximum.value;

    function update() {
        if ([floors, maximum, rooms].some(field => !field.validity.valid)) {
            summary.textContent = "Enter valid counts to estimate inventory.";
            return;
        }
        const floorCount = floors.valueAsNumber;
        const roomCount = floorCount * rooms.valueAsNumber;
        const bedsPerRoom = capacities[configuration.value || summary.dataset.default];
        const bedCount = roomCount * bedsPerRoom;
        const source = configuration.value ? "Floor override" : "Building default";
        let warning = "";
        if (floorCount > limits.remaining) warning = " · Exceeds remaining floor slots";
        else if (rooms.valueAsNumber > maximum.valueAsNumber) warning = " · Exceeds room limit per floor";
        else if (roomCount > limits.rooms || bedCount > limits.beds) warning = " · Exceeds batch limit";
        summary.textContent = `${source} · ${floorCount} new floors · ${roomCount} rooms · ${bedCount} beds${warning}`;
    }

    maximum.addEventListener("input", () => {
        if (followMaximum) rooms.value = maximum.value;
        update();
    });
    rooms.addEventListener("input", () => {
        followMaximum = rooms.value === maximum.value;
        update();
    });
    floors.addEventListener("input", update);
    configuration.addEventListener("change", update);
    update();
})();
