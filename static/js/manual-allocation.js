(() => {
    const add = document.querySelector("#add-allocation-row");
    if (!add) return;
    const rows = document.querySelector("#allocation-rows");
    const total = document.querySelector("#id_selections-TOTAL_FORMS");
    const maximum = Number(rows.dataset.maximum);
    const template = document.querySelector("#allocation-row-template");
    add.hidden = false;
    add.disabled = Number(total.value) >= maximum;
    add.addEventListener("click", () => {
        const count = Number(total.value);
        if (count >= maximum) return;
        const row = template.content.cloneNode(true);
        for (const element of row.querySelectorAll("[id], [name], [for]")) {
            for (const attribute of ["id", "name", "for", "aria-describedby"]) {
                const value = element.getAttribute(attribute);
                if (value) element.setAttribute(attribute, value.replaceAll("__prefix__", count));
            }
        }
        const firstField = row.querySelector("select");
        rows.append(row);
        total.value = count + 1;
        add.disabled = Number(total.value) >= maximum;
        firstField.focus();
    });
})();
