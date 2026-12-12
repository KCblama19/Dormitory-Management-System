(() => {
    const campus = document.getElementById("id_campus");
    const building = document.getElementById("id_building");
    if (!campus || !building) return;

    const options = Array.from(building.options);
    function filterBuildings() {
        const selected = building.value;
        const matching = options.filter(option => !option.value || option.dataset.campus === campus.value);
        building.replaceChildren(...matching);
        building.value = matching.some(option => option.value === selected) ? selected : "";
    }
    campus.addEventListener("change", filterBuildings);
    filterBuildings();
})();
