(() => {
    const read = id => JSON.parse(document.getElementById(id).textContent);
    const setup = document.querySelector("#setup-summary");
    const generation = document.querySelector("#generation-summary");
    const summary = setup || generation;
    if (!summary) return;

    const capacities = read("setup-bed-capacities");
    const fields = summary.closest("form").elements;
    const configuration = fields.bed_configuration_override;

    if (generation) {
        const floors = read("generation-floors");
        const update = () => {
            const floor = floors[fields.floor.value];
            if (!floor) {
                summary.textContent = "Select a floor to estimate inventory.";
                return;
            }
            const count = fields.count.valueAsNumber;
            const beds = capacities[configuration.value] ?? floor.beds;
            const source = configuration.value ? "Room override" : `${floor.source} · ${floor.configuration}`;
            const slots = floor.remaining === null ? "No floor room limit" : `${floor.remaining} remaining room slots`;
            const estimate = Number.isInteger(count) && count > 0 ? ` · ${count} rooms · ${count * beds} beds` : "";
            const warning = floor.remaining !== null && count > floor.remaining ? " · Exceeds remaining room slots" : "";
            summary.textContent = `${source} · ${beds} beds per room · ${slots}${estimate}${warning}`;
        };
        for (const field of [fields.floor, fields.count, configuration]) field.addEventListener("input", update);
        update();
        return;
    }

    const limits = read("setup-limits");
    const {floor_count: floors, max_rooms_per_floor: maximum, rooms_per_floor: rooms} = fields;
    let followMaximum = rooms.value === maximum.value;

    function update() {
        if ([floors, maximum, rooms].some(field => !field.validity.valid)) {
            summary.textContent = "Enter valid counts to estimate inventory.";
            return;
        }
        const floorCount = floors.valueAsNumber;
        const roomCount = floorCount * rooms.valueAsNumber;
        const bedsPerRoom = capacities[configuration.value || setup.dataset.default];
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
