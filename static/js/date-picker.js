(() => {
    const selector = 'input[type="date"], input[type="datetime-local"]';
    if (!HTMLElement.prototype.showPopover ||
        !CSS.supports("selector(input::-webkit-calendar-picker-indicator)")) return;

    const locale = document.documentElement.lang || "en";
    const monthName = new Intl.DateTimeFormat(locale, {month: "long", timeZone: "UTC"});
    const weekday = new Intl.DateTimeFormat(locale, {weekday: "short", timeZone: "UTC"});
    const dateName = new Intl.DateTimeFormat(locale, {dateStyle: "full", timeZone: "UTC"});
    const iso = date => date.toISOString().slice(0, 10);
    // UTC is only used for calendar arithmetic. The native value is a wall date or wall time.
    function dateAt(year, month, day = 1) {
        const date = new Date(0);
        date.setUTCFullYear(year, month, day);
        return date;
    }

    function button(label, icon) {
        const control = document.createElement("button");
        control.type = "button";
        control.setAttribute("aria-label", label);
        const image = document.createElement("i");
        image.className = "bi bi-" + icon;
        image.setAttribute("aria-hidden", "true");
        control.append(image);
        return control;
    }

    let count = 0;
    function enhance(input) {
        if (input.closest(".dms-date-field")) return;
        const field = document.createElement("span");
        field.className = "dms-date-field";
        const label = input.labels?.[0]?.textContent.trim().replace(/[:*\s]+$/, "") ||
            input.getAttribute("aria-label");
        const trigger = button(label ? "Open calendar for " + label : "Open calendar", "calendar3");
        trigger.className = "dms-date-trigger";
        trigger.setAttribute("aria-haspopup", "dialog");
        trigger.setAttribute("aria-expanded", "false");
        const popup = document.createElement("div");
        popup.className = "dms-date-popup";
        popup.id = "dms-date-popup-" + ++count;
        popup.setAttribute("popover", "auto");
        popup.setAttribute("role", "dialog");
        popup.setAttribute("aria-label", label ? label + " calendar" : "Calendar");
        trigger.setAttribute("aria-controls", popup.id);
        popup.innerHTML = `
            <div class="dms-date-navigation">
                <select aria-label="Month"></select>
                <input type="number" aria-label="Year" min="1" max="9999" step="1">
            </div>
            <p class="visually-hidden" aria-live="polite"></p>
            <table role="grid"><thead><tr></tr></thead><tbody></tbody></table>
        `;
        const navigation = popup.firstElementChild;
        const month = navigation.querySelector("select");
        const year = navigation.querySelector("input");
        // Popup controls have no form owner. Only the original field is submitted or validated.
        year.setAttribute("form", popup.id);
        const previous = button("Previous month", "chevron-left");
        const next = button("Next month", "chevron-right");
        navigation.prepend(previous);
        navigation.append(next);
        const announcement = popup.querySelector("[aria-live]");
        const grid = popup.querySelector("table");
        const header = grid.tHead.rows[0];
        for (let index = 0; index < 12; index++) {
            month.add(new Option(monthName.format(dateAt(2024, index)), index));
            if (index < 7) {
                const cell = document.createElement("th");
                cell.scope = "col";
                cell.textContent = weekday.format(dateAt(2024, 8, index + 1));
                header.append(cell);
            }
        }

        let time;
        if (input.type === "datetime-local") {
            const timeLabel = document.createElement("label");
            timeLabel.textContent = "Time";
            time = document.createElement("input");
            time.type = "time";
            time.step = input.step;
            time.required = true;
            time.setAttribute("form", popup.id);
            timeLabel.append(time);
            popup.append(timeLabel);
        }
        input.before(field);
        field.append(input, trigger, popup);

        let active, today, selected, lower, upper;
        const within = value => value >= lower && value <= upper;
        function move(date, focus = false) {
            const value = date.getUTCFullYear() < 1 ? lower :
                date.getUTCFullYear() > 9999 ? upper : iso(date);
            active = new Date(Math.min(Math.max(Date.parse(value), Date.parse(lower)), Date.parse(upper)));
            render(focus);
        }

        function render(focus) {
            const shownYear = active.getUTCFullYear();
            const shownMonth = active.getUTCMonth();
            const first = dateAt(shownYear, shownMonth);
            const last = dateAt(shownYear, shownMonth + 1, 0);
            let activeButton;
            month.value = shownMonth;
            year.value = shownYear;
            year.min = Number(lower.slice(0, 4));
            year.max = Number(upper.slice(0, 4));
            previous.disabled = iso(first) <= lower;
            next.disabled = iso(last) >= upper;
            for (const option of month.options) {
                const index = Number(option.value);
                option.disabled = iso(dateAt(shownYear, index + 1, 0)) < lower ||
                    iso(dateAt(shownYear, index)) > upper;
            }
            const title = monthName.format(first) + " " + shownYear;
            if (announcement.textContent !== title) announcement.textContent = title;
            grid.setAttribute("aria-label", title);
            const body = grid.tBodies[0];
            body.replaceChildren();
            for (let slot = 0; slot < first.getUTCDay() + last.getUTCDate(); slot++) {
                const row = slot % 7 === 0 ? body.insertRow() : body.rows[body.rows.length - 1];
                const cell = row.insertCell();
                const day = slot - first.getUTCDay() + 1;
                if (day < 1) continue;
                const date = dateAt(shownYear, shownMonth, day);
                const value = iso(date);
                const control = document.createElement("button");
                control.type = "button";
                control.dataset.date = value;
                control.textContent = day;
                control.setAttribute("aria-label", dateName.format(date));
                cell.setAttribute("aria-selected", String(selected === value));
                if (value === today) control.setAttribute("aria-current", "date");
                control.disabled = !within(value);
                control.tabIndex = value === iso(active) ? 0 : -1;
                if (control.tabIndex === 0) activeButton = control;
                cell.append(control);
            }
            if (focus) activeButton?.focus({preventScroll: true});
        }

        function moveMonth(shownYear, shownMonth, focus = false) {
            const last = dateAt(shownYear, shownMonth + 1, 0).getUTCDate();
            move(dateAt(shownYear, shownMonth, Math.min(active.getUTCDate(), last)), focus);
        }

        previous.addEventListener("click", () => {
            moveMonth(active.getUTCFullYear(), active.getUTCMonth() - 1);
            if (previous.disabled) month.focus();
        });
        next.addEventListener("click", () => {
            moveMonth(active.getUTCFullYear(), active.getUTCMonth() + 1);
            if (next.disabled) month.focus();
        });
        month.addEventListener("change", () => moveMonth(active.getUTCFullYear(), Number(month.value)));
        year.addEventListener("change", () => {
            if (year.validity.valid && year.value) {
                moveMonth(Number(year.value), active.getUTCMonth());
            } else {
                year.value = active.getUTCFullYear();
            }
        });
        year.addEventListener("keydown", event => {
            if (event.key === "Enter") {
                event.preventDefault();
                year.blur();
                year.focus();
            }
        });

        function close() {
            popup.hidePopover();
            trigger.focus({preventScroll: true});
        }

        trigger.addEventListener("click", () => {
            if (popup.matches(":popover-open")) close();
            else if (!input.matches(":disabled, [readonly]")) popup.showPopover({source: trigger});
        });
        popup.addEventListener("keydown", event => {
            if (event.key === "Escape") {
                event.preventDefault();
                event.stopPropagation();
                close();
            }
        });
        grid.addEventListener("keydown", event => {
            if (!event.target.dataset.date) return;
            const day = active.getUTCDate();
            const offsets = {
                ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7,
                Home: -active.getUTCDay(), End: 6 - active.getUTCDay(),
            };
            if (event.key === "PageUp" || event.key === "PageDown") {
                event.preventDefault();
                const step = (event.key === "PageUp" ? -1 : 1) * (event.shiftKey ? 12 : 1);
                moveMonth(active.getUTCFullYear(), active.getUTCMonth() + step, true);
            } else if (Object.hasOwn(offsets, event.key)) {
                event.preventDefault();
                move(dateAt(active.getUTCFullYear(), active.getUTCMonth(), day + offsets[event.key]), true);
            }
        });
        grid.addEventListener("click", event => {
            const value = event.target.dataset.date;
            if (!value) return;
            if (time && !time.reportValidity()) return;
            input.value = time ? value + "T" + time.value : value;
            close();
            input.dispatchEvent(new Event("input", {bubbles: true}));
            input.dispatchEvent(new Event("change", {bubbles: true}));
        });

        function position() {
            if (!popup.matches(":popover-open")) return;
            if (!field.getClientRects().length) {
                popup.hidePopover();
                return;
            }
            const anchor = field.getBoundingClientRect();
            const width = document.documentElement.clientWidth;
            popup.style.left = Math.max(8, Math.min(anchor.right - popup.offsetWidth, width - popup.offsetWidth - 8)) + "px";
            const below = anchor.bottom + 6;
            const above = anchor.top - popup.offsetHeight - 6;
            popup.style.top = Math.max(8, below + popup.offsetHeight <= innerHeight - 8 || above < 8 ?
                Math.min(below, innerHeight - popup.offsetHeight - 8) : above) + "px";
        }

        popup.addEventListener("beforetoggle", event => {
            const open = event.newState === "open";
            trigger.setAttribute("aria-expanded", String(open));
            if (!open) {
                document.removeEventListener("scroll", position, true);
                window.removeEventListener("resize", position);
                return;
            }
            if (input.matches(":disabled, [readonly]")) {
                event.preventDefault();
                trigger.setAttribute("aria-expanded", "false");
                return;
            }
            const local = new Date();
            today = document.querySelector("[data-calendar-today]")?.dataset.calendarToday ||
                iso(dateAt(local.getFullYear(), local.getMonth(), local.getDate()));
            selected = input.value.split("T")[0];
            lower = input.min.split("T")[0] || "0001-01-01";
            upper = input.max.split("T")[0] || "9999-12-31";
            if (time) time.value = input.value.split("T")[1] || "";
            move(new Date(selected || today));
        });
        popup.addEventListener("toggle", event => {
            if (event.newState !== "open") return;
            position();
            grid.querySelector('[tabindex="0"]')?.focus({preventScroll: true});
            document.addEventListener("scroll", position, true);
            window.addEventListener("resize", position);
        });
        field.addEventListener("focusout", event => {
            if (event.relatedTarget && !field.contains(event.relatedTarget) && popup.matches(":popover-open")) {
                popup.hidePopover();
            }
        });
    }

    function scan(root) {
        if (!(root instanceof Element)) return;
        if (root.matches(selector) && !root.matches(":disabled, [readonly]")) enhance(root);
        root.querySelectorAll(selector).forEach(input => {
            if (!input.matches(":disabled, [readonly]")) enhance(input);
        });
    }

    scan(document.body);
    new MutationObserver(records => {
        for (const record of records) record.addedNodes.forEach(scan);
    }).observe(document.body, {childList: true, subtree: true});
})();
