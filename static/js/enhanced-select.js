(() => {
    if (!HTMLElement.prototype.showPopover) return;
    let sequence = 0;
    let closeOpen;
    let positionOpen;
    const enhanced = new WeakSet();
    const selector = "select:not([multiple], [data-timezone-picker], [data-native-select])";

    function enhance(select) {
        const labels = [...select.labels];
        if (enhanced.has(select) || select.hidden || select.size > 1 || !labels.length ||
            labels.some(label => label.contains(select))) return;
        enhanced.add(select);
        const id = select.id ? select.id + "-trigger" : "dms-choice-" + ++sequence;
        const shell = document.createElement("span");
        shell.className = "dms-select-shell";
        const input = document.createElement("input");
        input.type = "text";
        input.className = "form-control dms-select-input";
        input.id = id;
        input.autocomplete = "off";
        input.setAttribute("role", "combobox");
        input.setAttribute("aria-expanded", "false");
        input.setAttribute("aria-controls", id + "-list");
        input.setAttribute("aria-labelledby", labels.map((label, index) => {
            label.id ||= id + "-label-" + index;
            return label.id;
        }).join(" "));
        for (const attribute of ["aria-describedby", "aria-invalid", "aria-required"]) {
            if (select.hasAttribute(attribute)) input.setAttribute(attribute, select.getAttribute(attribute));
        }
        if (select.required) input.setAttribute("aria-required", "true");
        const icon = document.createElement("i");
        icon.className = "bi bi-chevron-down dms-select-chevron";
        icon.setAttribute("aria-hidden", "true");
        const popup = document.createElement("div");
        popup.className = "dms-select-popup";
        popup.popover = "manual";
        const list = document.createElement("div");
        list.id = id + "-list";
        list.setAttribute("role", "listbox");
        list.setAttribute("aria-labelledby", input.getAttribute("aria-labelledby"));
        const empty = document.createElement("div");
        empty.className = "dms-select-empty";
        empty.textContent = "No matching options";
        empty.setAttribute("role", "status");
        popup.append(list, empty);
        const validation = document.createElement("span");
        validation.id = id + "-validation";
        validation.className = "small text-danger";
        validation.hidden = true;
        validation.setAttribute("role", "alert");
        const description = input.getAttribute("aria-describedby");
        shell.append(input, icon, popup);
        select.after(shell);
        shell.after(validation);

        let open = false;
        let searchable = false;
        let active = -1;
        let rows = [];
        function sync() {
            input.disabled = select.matches(":disabled");
            if (input.disabled && open) close();
            if (!open) {
                searchable = select.options.length > 8 || select.hasAttribute("data-searchable") ||
                    [...select.options].some(option => option.text.includes(" · "));
                input.readOnly = !searchable;
                if (searchable) input.setAttribute("aria-autocomplete", "list");
                else input.removeAttribute("aria-autocomplete");
            }
            if (select.required) input.setAttribute("aria-required", "true");
            else input.removeAttribute("aria-required");
            if (!open) input.value = select.selectedOptions[0]?.text ?? "";
        }
        function position() {
            if (!input.isConnected) {
                close();
                return;
            }
            const rect = input.getBoundingClientRect();
            const viewport = window.visualViewport;
            const left = viewport?.offsetLeft ?? 0;
            const top = viewport?.offsetTop ?? 0;
            const viewportWidth = viewport?.width ?? window.innerWidth;
            const viewportHeight = viewport?.height ?? window.innerHeight;
            const width = Math.min(viewportWidth - 16, Math.max(rect.width, searchable ? 296 : 0));
            const below = top + viewportHeight - rect.bottom - 10;
            const above = rect.top - top - 10;
            const flip = below < 200 && above > below;
            popup.style.width = width + "px";
            popup.style.left = Math.max(left + 8, Math.min(rect.left, left + viewportWidth - width - 8)) + "px";
            popup.style.maxHeight = Math.max(48, Math.min(300, flip ? above : below)) + "px";
            popup.style.top = (flip ? rect.top - 4 - popup.offsetHeight : rect.bottom + 4) + "px";
        }
        function activate(index) {
            rows[active]?.element.classList.remove("is-active");
            active = index;
            if (active < 0) {
                input.removeAttribute("aria-activedescendant");
                return;
            }
            const row = rows[active].element;
            row.classList.add("is-active");
            input.setAttribute("aria-activedescendant", row.id);
            const listRect = popup.getBoundingClientRect();
            const rowRect = row.getBoundingClientRect();
            if (rowRect.bottom > listRect.bottom) popup.scrollTop += rowRect.bottom - listRect.bottom;
            if (rowRect.top < listRect.top) popup.scrollTop -= listRect.top - rowRect.top;
        }
        function render(term = "") {
            active = -1;
            input.removeAttribute("aria-activedescendant");
            rows = [];
            list.replaceChildren();
            const query = term.trim().toLocaleLowerCase();
            for (const option of select.options) {
                const group = option.closest("optgroup");
                const label = group ? group.label + " · " + option.text : option.text;
                if (!label.toLocaleLowerCase().includes(query) || option.hidden || group?.hidden) continue;
                const element = document.createElement("div");
                element.className = "dms-select-option";
                element.id = id + "-option-" + option.index;
                element.setAttribute("role", "option");
                element.setAttribute("aria-selected", String(option.selected));
                const [primary, ...context] = label.split(" · ");
                element.append(primary);
                if (context.length) {
                    const location = document.createElement("span");
                    location.className = "dms-select-option-context";
                    location.textContent = context.join(" · ");
                    element.append(location);
                }
                if (option.selected) {
                    const checkmark = document.createElement("span");
                    checkmark.className = "dms-select-option-check";
                    checkmark.setAttribute("aria-hidden", "true");
                    checkmark.textContent = "✓";
                    element.append(checkmark);
                }
                if (option.disabled || group?.disabled) {
                    element.setAttribute("aria-disabled", "true");
                } else {
                    const index = rows.length;
                    rows.push({element, option});
                    element.addEventListener("pointerdown", (event) => event.preventDefault());
                    element.addEventListener("click", () => commit(index));
                }
                list.append(element);
            }
            empty.hidden = list.childElementCount > 0;
            position();
        }
        function close() {
            if (!open) return;
            open = false;
            if (popup.matches(":popover-open")) popup.hidePopover();
            input.setAttribute("aria-expanded", "false");
            input.removeAttribute("aria-activedescendant");
            input.placeholder = "";
            closeOpen = null;
            positionOpen = null;
            sync();
        }
        function show(last = false) {
            if (open || input.disabled) return;
            closeOpen?.();
            popup.showPopover();
            open = true;
            closeOpen = close;
            positionOpen = position;
            input.setAttribute("aria-expanded", "true");
            if (searchable) {
                input.value = "";
                input.placeholder = "Search choices";
            }
            render();
            activate(last ? rows.length - 1 : rows.findIndex(({option}) => option.selected));
        }
        function commit(index) {
            if (!rows[index]) return;
            const oldIndex = select.selectedIndex;
            select.selectedIndex = rows[index].option.index;
            close();
            if (oldIndex !== select.selectedIndex) {
                select.dispatchEvent(new Event("input", {bubbles: true}));
                select.dispatchEvent(new Event("change", {bubbles: true}));
            }
            input.focus({preventScroll: true});
        }

        input.addEventListener("focus", () => {
            sync();
            if (searchable) input.select();
        });
        input.addEventListener("click", () => show());
        input.addEventListener("blur", close);
        input.addEventListener("input", () => {
            const term = input.value;
            show();
            input.value = term;
            render(term);
        });
        input.addEventListener("keydown", (event) => {
            const key = event.key;
            if (key === "Escape" && open) {
                event.preventDefault();
                event.stopPropagation();
                close();
            } else if (key === "ArrowDown" || key === "ArrowUp") {
                event.preventDefault();
                if (!open) show(key === "ArrowUp");
                else if (rows.length) activate(Math.max(0, Math.min(rows.length - 1, active + (key === "ArrowDown" ? 1 : -1))));
            } else if (!searchable && open && (key === "Home" || key === "End")) {
                event.preventDefault();
                activate(key === "Home" ? (rows.length ? 0 : -1) : rows.length - 1);
            } else if (key === "Enter" || (!searchable && key === " ")) {
                event.preventDefault();
                if (!open) show();
                else commit(active);
            }
        });
        select.addEventListener("change", () => {
            sync();
            if (select.validity.valid) clearValidation();
        });
        select.addEventListener("invalid", (event) => {
            event.preventDefault();
            input.setAttribute("aria-invalid", "true");
            input.setAttribute("aria-describedby", [description, validation.id].filter(Boolean).join(" "));
            validation.textContent = select.validationMessage;
            validation.hidden = false;
            const firstInvalid = Array.from(select.form?.elements ?? [select]).find(
                control => control.willValidate && !control.validity.valid,
            );
            if (firstInvalid === select) {
                input.focus();
                show();
            }
        });
        select.addEventListener("dms:form-reset", () => {
            close();
            sync();
            clearValidation();
        });
        function clearValidation() {
            input.removeAttribute("aria-invalid");
            if (description) input.setAttribute("aria-describedby", description);
            else input.removeAttribute("aria-describedby");
            validation.hidden = true;
        }
        new MutationObserver(() => {
            sync();
            if (open) {
                render(searchable ? input.value : "");
                activate(rows.findIndex(({option}) => option.selected));
            }
        }).observe(select, {attributes: true, childList: true, subtree: true});
        for (const label of labels) label.htmlFor = id;
        const alreadyFocused = document.activeElement === select;
        select.classList.add("dms-select-native");
        select.hidden = true;
        sync();
        if (alreadyFocused) input.focus({preventScroll: true});
    }

    function scan(node) {
        if (node.nodeType !== Node.ELEMENT_NODE || node.closest(".dms-select-shell")) return;
        if (node.matches(selector)) enhance(node);
        node.querySelectorAll(selector).forEach(enhance);
    }

    document.addEventListener("pointerdown", (event) => {
        if (!event.target.closest(".dms-select-shell")) closeOpen?.();
    });
    document.addEventListener("reset", (event) => {
        if (!(event.target instanceof HTMLFormElement)) return;
        window.setTimeout(() => {
            for (const control of event.target.elements) {
                if (enhanced.has(control)) control.dispatchEvent(new Event("dms:form-reset"));
            }
        });
    });
    window.addEventListener("resize", () => positionOpen?.());
    window.visualViewport?.addEventListener("resize", () => positionOpen?.());
    window.visualViewport?.addEventListener("scroll", () => positionOpen?.());
    document.addEventListener("scroll", (event) => {
        if (!event.target.closest?.(".dms-select-popup")) positionOpen?.();
    }, true);
    scan(document.body);
    new MutationObserver((changes) => {
        for (const change of changes) change.addedNodes.forEach(scan);
        if (changes.some(change => change.removedNodes.length)) positionOpen?.();
    }).observe(document.body, {childList: true, subtree: true});
})();
