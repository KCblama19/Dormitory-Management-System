(() => {
    const form = document.querySelector("[data-allocation-workspace]");
    if (!form) return;

    const list = form.querySelector("[data-selected-list]");
    if (list) {
        const count = form.querySelector("[data-selected-count]");
        const clear = form.querySelector("[data-clear-roster]");
        const checkboxes = [...form.querySelectorAll("[data-roster-checkbox]")];
        const offPageCount = form.querySelectorAll("[data-off-page-student]").length;
        const rows = new Map([...list.children].map(row => [row.dataset.selectedId, row]));
        const refreshCount = () => {
            const total = offPageCount + checkboxes.filter(input => input.checked).length;
            count.textContent = total;
            clear.hidden = total === 0;
        };
        const addRow = input => {
            const row = document.createElement("li");
            row.className = "dms-allocation-summary-row py-1";
            const student = document.createElement("span");
            student.textContent = `${input.dataset.name} ${input.dataset.studentId}`;
            const remove = document.createElement("button");
            remove.type = "submit";
            remove.name = "remove_student";
            remove.value = input.value;
            remove.formNoValidate = true;
            remove.className = "btn btn-outline-secondary btn-sm";
            remove.textContent = "Remove";
            remove.setAttribute("aria-label", `Remove ${input.dataset.name} ${input.dataset.studentId}`);
            row.append(student, remove);
            list.append(row);
            rows.set(input.value, row);
            return row;
        };
        checkboxes.forEach(input => input.addEventListener("change", () => {
            const row = rows.get(input.value) || (input.checked && addRow(input));
            if (row) row.hidden = !input.checked;
            refreshCount();
        }));
        list.addEventListener("click", event => {
            const button = event.target.closest('button[name="remove_student"]');
            const input = button && checkboxes.find(checkbox => checkbox.value === button.value);
            if (!input) return;
            event.preventDefault();
            input.checked = false;
            input.dispatchEvent(new Event("change"));
            input.focus();
        });
    }

    const manual = form.querySelector("[data-manual-workspace]");
    if (manual) {
        const rows = [...manual.querySelectorAll("[data-manual-row]")].map(element => ({
            button: element.querySelector("[data-manual-student]"),
            field: element.querySelector(".dms-form-field"),
            select: element.querySelector("select"),
            name: element.querySelector("[data-student-name]").textContent,
            label: element.querySelector("[data-bed-label]"),
            gender: element.dataset.gender,
        }));
        const tiles = [...manual.querySelectorAll("[data-manual-bed]")];
        const count = manual.querySelector("[data-mapping-count]");
        const activeName = manual.querySelector("[data-active-student]");
        const remove = manual.querySelector("[data-remove-bed]");
        let active = rows.find(row => !row.select.value) || rows[0];

        function render() {
            activeName.textContent = active.name;
            count.textContent = `${rows.filter(row => row.select.value).length} of ${rows.length} students assigned beds`;
            rows.forEach(row => {
                row.button.setAttribute("aria-pressed", String(row === active));
                const tile = tiles.find(bed => bed.dataset.manualBed === row.select.value);
                row.label.textContent = tile ? tile.querySelector("strong").textContent : "Unassigned";
            });
            const otherGenderSelected = rows.some(row => row.select.value && row.gender !== active.gender);
            tiles.forEach(tile => {
                const value = tile.dataset.manualBed;
                const selected = active.select.value === value;
                const taken = rows.some(row => row !== active && row.select.value === value);
                const allowed = !otherGenderSelected && [...active.select.options].some(option => option.value === value);
                let state = tile.dataset.bedState;
                if (state === "Available") {
                    if (selected) state = "Selected";
                    else if (taken) state = "Selected for another student";
                    else if (!allowed) state = "Incompatible";
                }
                tile.disabled = !allowed || taken || tile.dataset.bedState !== "Available";
                tile.setAttribute("aria-pressed", String(selected));
                tile.querySelector("[data-manual-state]").textContent = state;
                tile.querySelector("i").className = `bi ${selected ? "bi-check-lg" : tile.dataset.bedIcon}`;
            });
            remove.disabled = !active.select.value;
        }

        rows.forEach(row => {
            row.button.hidden = false;
            // Keep native fields visible on validation errors so their messages remain accessible.
            if (!row.field.classList.contains("has-errors")) row.field.hidden = true;
            row.select.addEventListener("change", render);
            row.button.addEventListener("click", () => {
                active = row;
                render();
            });
        });
        tiles.forEach(tile => tile.addEventListener("click", () => {
            active.select.value = tile.dataset.manualBed;
            render();
        }));
        remove.addEventListener("click", () => {
            active.select.value = "";
            render();
            active.button.focus();
        });
        count.hidden = false;
        manual.querySelector("[data-manual-beds]").hidden = false;
        render();
    }

    form.addEventListener("submit", event => {
        if (form.dataset.submitting) {
            event.preventDefault();
            return;
        }
        if (["reserve", "confirm_reserve", "confirm_save"].includes(event.submitter?.value)) {
            form.dataset.submitting = "true";
            event.submitter.setAttribute("aria-disabled", "true");
        }
    });
    window.addEventListener("pageshow", () => {
        delete form.dataset.submitting;
        form.querySelector('[aria-disabled="true"]')?.removeAttribute("aria-disabled");
    });
})();
