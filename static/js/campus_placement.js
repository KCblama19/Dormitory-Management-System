(() => {
    const selector = "select[data-campus-control]";
    const initialized = new WeakSet();

    function bind(building) {
        if (initialized.has(building)) return;
        const campus = building.form?.elements.namedItem(building.dataset.campusControl);
        if (!(campus instanceof HTMLSelectElement)) return;
        initialized.add(building);
        const options = [...building.options];

        function filter(reset = false) {
            const previous = building.value;
            const selected = reset ? options.find(option => option.defaultSelected)?.value : previous;
            const matching = options.filter(option => !option.value || option.dataset.campus === campus.value);
            building.replaceChildren(...matching);
            building.disabled = !campus.value || !matching.some(option => option.value && !option.disabled);
            building.value = matching.some(option => option.value === selected) ? selected : "";
            if (previous !== building.value) building.dispatchEvent(new Event("change", {bubbles: true}));
        }

        campus.addEventListener("change", () => filter());
        building.form.addEventListener("reset", () => window.setTimeout(() => filter(true)));
        filter();
    }

    function scan(node) {
        if (!(node instanceof Element)) return;
        if (node.matches(selector)) bind(node);
        node.querySelectorAll(selector).forEach(bind);
    }

    scan(document.body);
    new MutationObserver(changes => {
        for (const change of changes) change.addedNodes.forEach(scan);
    }).observe(document.body, {childList: true, subtree: true});
})();
