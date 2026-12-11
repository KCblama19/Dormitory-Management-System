(() => {
    const summary = document.querySelector("#setup-summary");
    if (!summary) return;
    const capacities = JSON.parse(document.querySelector("#setup-bed-capacities").textContent);
    const form = summary.closest("form");
    const { floor_count: floors, max_rooms_per_floor: maximum,
        rooms_per_floor: rooms, bed_configuration_override: configuration } = form.elements;
    let followMaximum = rooms.value === maximum.value;

    function update() {
        const floorCount = Number(floors.value);
        const roomCount = floorCount * Number(rooms.value);
        const bedsPerRoom = capacities[configuration.value || summary.dataset.default];
        summary.textContent = `${floorCount} new floors · ${roomCount} new rooms · ${roomCount * bedsPerRoom} new beds (${bedsPerRoom} per room)`;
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
