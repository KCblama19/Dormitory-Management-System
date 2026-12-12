(() => {
    const normalize = text => text.normalize("NFKD").replace(/\p{M}/gu, "")
        .toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();

    function offsetMinutes(text) {
        const query = text.trim().replace(/\s+/g, "").replace("−", "-");
        if (/^(utc|gmt)$/i.test(query)) return 0;
        const match = query.match(/^(?:utc|gmt)?([+-])(\d{1,2})(?::?(\d{2}))?$/i);
        if (!match || Number(match[3]) >= 60) return null;
        return (match[1] === "-" ? -1 : 1) * (Number(match[2]) * 60 + Number(match[3] || 0));
    }

    function enhance(select) {
        if (select.hidden || !select.id || !select.labels.length) return;

        const container = document.createElement("div");
        container.className = "dms-timezone";
        const trigger = document.createElement("button");
        trigger.type = "button";
        trigger.id = select.id + "-trigger";
        trigger.className = "form-control dms-timezone-trigger";
        const label = select.labels[0];
        if (!label.id) label.id = select.id + "-label";
        trigger.setAttribute("aria-labelledby", label.id + " " + trigger.id);
        const popup = document.createElement("div");
        popup.id = select.id + "-popup";
        popup.className = "dms-timezone-popup";
        popup.hidden = true;
        trigger.setAttribute("aria-controls", popup.id);
        trigger.setAttribute("aria-expanded", "false");

        const search = document.createElement("input");
        search.type = "search";
        search.className = "form-control";
        search.placeholder = "Search city, country or UTC offset";
        search.setAttribute("role", "combobox");
        search.setAttribute("aria-label", "Search " + label.textContent.trim().toLowerCase());
        search.setAttribute("aria-autocomplete", "list");
        search.setAttribute("aria-expanded", "false");

        const list = document.createElement("ul");
        list.id = select.id + "-results";
        list.className = "dms-timezone-list";
        list.setAttribute("role", "listbox");
        list.setAttribute("aria-labelledby", label.id);
        search.setAttribute("aria-controls", list.id);
        const count = document.createElement("div");
        count.className = "dms-timezone-count";
        count.setAttribute("role", "status");
        popup.append(search, list, count);
        container.append(trigger, popup);

        let preferred = [];
        let localities = [];
        let active = -1;
        let results = [];

        function sync() {
            trigger.textContent = select.selectedOptions[0]?.text || "Select a timezone";
            trigger.disabled = select.disabled;
            for (const attr of ["aria-invalid", "aria-describedby"]) {
                const value = select.getAttribute(attr);
                if (value) trigger.setAttribute(attr, value);
                else trigger.removeAttribute(attr);
            }
        }

        function render() {
            const query = normalize(search.value);
            const offset = offsetMinutes(search.value);
            const rows = Array.from(select.options, option => {
                const [offsetLabel, location] = option.text.split(" — ");
                // Beijing is a verified locality in the campus geography catalog.
                const aliases = option.value === "Asia/Shanghai" ? ["Beijing"] : [];
                for (const [, name, ascii, zone] of localities) {
                    if (zone === option.value) aliases.push(name, ascii);
                }
                const terms = [option.value, location || option.text, ...aliases].filter(Boolean).map(normalize);
                let rank;
                if (!search.value.trim()) {
                    rank = option.selected ? 0 : preferred.includes(option.value) ? 1 : !option.value ? 2 : 3;
                } else if (offset !== null) {
                    rank = offsetMinutes(offsetLabel) === offset ? 0 : Infinity;
                } else {
                    rank = terms.includes(query) ? 0 : terms.some(term => term.startsWith(query)) ? 1
                        : query && terms.some(term => term.includes(query)) ? 2 : Infinity;
                }
                return {option, rank, location: location || option.text};
            }).filter(({rank, option}) => Number.isFinite(rank) && !option.disabled && (option.value || !select.required));
            rows.sort((a, b) => a.rank - b.rank || a.location.localeCompare(b.location));
            active = -1;
            search.removeAttribute("aria-activedescendant");
            list.scrollTop = 0;
            results = rows.map(({option}) => option);
            list.replaceChildren(...results.map((option, index) => {
                const item = document.createElement("li");
                item.id = list.id + "-" + index;
                item.setAttribute("role", "option");
                item.setAttribute("aria-selected", String(option.selected));
                item.textContent = option.text;
                if (option.selected) {
                    const check = document.createElement("i");
                    check.className = "bi bi-check2";
                    check.setAttribute("aria-hidden", "true");
                    item.prepend(check);
                }
                item.addEventListener("mousedown", event => event.preventDefault());
                item.addEventListener("click", () => choose(index));
                return item;
            }));
            count.textContent = results.length === 1 ? "1 timezone"
                : results.length ? results.length + " timezones" : "No matching timezones";
        }

        function toggle(open, restoreFocus = false) {
            popup.hidden = !open;
            trigger.setAttribute("aria-expanded", String(open));
            search.setAttribute("aria-expanded", String(open));
            if (open) {
                search.value = "";
                render();
                search.focus();
            } else if (restoreFocus) {
                trigger.focus();
            }
        }

        function choose(index) {
            if (!results[index]) return;
            select.value = results[index].value;
            select.dispatchEvent(new Event("change", {bubbles: true}));
            toggle(false, true);
        }

        trigger.addEventListener("click", () => toggle(popup.hidden, true));
        trigger.addEventListener("keydown", event => {
            if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                event.preventDefault();
                toggle(true);
            }
        });
        search.addEventListener("input", render);
        search.addEventListener("keydown", event => {
            if (event.key === "Escape") {
                event.preventDefault();
                event.stopPropagation();
                toggle(false, true);
            } else if (event.key === "Enter") {
                event.preventDefault();
                if (active >= 0) choose(active);
            } else if (["ArrowDown", "ArrowUp"].includes(event.key) && results.length) {
                event.preventDefault();
                list.children[active]?.classList.remove("is-active");
                const step = event.key === "ArrowDown" ? 1 : -1;
                active = active < 0 && step < 0 ? results.length - 1
                    : (active + step + results.length) % results.length;
                const item = list.children[active];
                item.classList.add("is-active");
                item.scrollIntoView({block: "nearest"});
                search.setAttribute("aria-activedescendant", item.id);
            }
        });
        container.addEventListener("focusout", event => {
            if (!container.contains(event.relatedTarget)) toggle(false);
        });
        select.addEventListener("change", sync);
        select.addEventListener("timezone:context", event => {
            ({preferred, localities} = event.detail);
            if (!popup.hidden) render();
        });
        select.addEventListener("invalid", event => {
            event.preventDefault();
            trigger.setAttribute("aria-invalid", "true");
            trigger.focus();
            trigger.setAttribute("aria-describedby", [select.getAttribute("aria-describedby"), validation.id].filter(Boolean).join(" "));
            container.after(validation);
            validation.textContent = select.validationMessage;
        });
        const validation = document.createElement("div");
        validation.id = select.id + "-client-error";
        validation.className = "dms-field-feedback";
        validation.setAttribute("role", "alert");
        select.addEventListener("change", () => validation.remove());
        select.form?.addEventListener("reset", () => setTimeout(() => {
            validation.remove();
            toggle(false);
            sync();
        }, 0));

        sync();
        select.after(container);
        label.htmlFor = trigger.id;
        select.hidden = true;
    }

    function initialize(scope) {
        scope.querySelectorAll("select[data-timezone-picker]").forEach(enhance);
    }

    initialize(document);
    document.addEventListener("shown.bs.modal", event => initialize(event.target));
})();
