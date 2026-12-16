(() => {
    const drawer = document.getElementById("record-drawer");
    if (!drawer?.showModal || !window.fetch) return;
    const body = drawer.querySelector("[data-drawer-body]");
    const footer = drawer.querySelector("[data-drawer-footer]");
    const close = drawer.querySelector("[data-drawer-close]");
    const title = drawer.querySelector("#record-drawer-title");
    const types = new Map([
        ["", {key: "booking", title: "Booking details",
            fragment: "template[data-booking-ticket]", body: "[data-ticket-body]", footer: "[data-ticket-footer]"}],
        ["bed", {key: "bed", title: "Bed inspection",
            fragment: "template[data-bed-inspection]", body: "[data-bed-body]", footer: "[data-bed-footer]"}],
        ["allocation-proposal", {key: "allocation-proposal", title: "Review allocation proposal",
            fragment: "template[data-allocation-proposal]", body: "[data-proposal-body]", footer: "[data-proposal-footer]"}],
        ["housing", {key: "housing", title: "Accommodation assignment",
            fragment: "template[data-housing-record]", body: "[data-housing-body]", footer: "[data-housing-footer]"}],
        ["housing-action", {key: "housing-action", title: "Housing action",
            fragment: "template[data-housing-action-fragment]", body: "[data-housing-body]", footer: "[data-housing-footer]"}],
    ]);
    let request;
    let trigger;
    let deciding = false;

    drawer.addEventListener("submit", async (event) => {
        const form = event.target;
        if (!form.matches("[data-housing-action]")) return;
        event.preventDefault();
        if (deciding) return;
        const controller = request;
        const error = form.closest("[data-housing-content]").querySelector("[data-housing-error]");
        const button = event.submitter;
        error.hidden = true;
        if (button) button.disabled = true;
        deciding = true;
        try {
            const response = await fetch(form.action, {
                method: "POST", body: new FormData(form), mode: "same-origin",
                headers: {"X-Record-Drawer": "housing-action"},
            });
            if (response.ok && !response.redirected) {
                const {location: target} = await response.json();
                window.location.assign(target);
                return;
            }
            if (request !== controller || !drawer.open) return;
            if (response.status === 422) {
                const html = new DOMParser().parseFromString(await response.text(), "text/html");
                const replacement = html.querySelector("template[data-housing-action-fragment]")
                    ?.content.querySelector("[data-housing-content]");
                if (replacement) {
                    body.replaceChildren(replacement);
                    const invalid = replacement.querySelector("[aria-invalid=true]:not([type=hidden])");
                    const summary = replacement.querySelector("[data-form-error], h2");
                    summary.setAttribute("tabindex", "-1");
                    (invalid || summary).focus();
                    return;
                }
            }
            error.textContent = "This action could not be saved. Open the full action page to check the current record.";
            error.hidden = false;
        } catch {
            if (request !== controller || !drawer.open) return;
            error.textContent = "Could not verify the result. Check the current assignment before trying again.";
            error.hidden = false;
        } finally {
            deciding = false;
            if (button) button.disabled = false;
        }
    });

    const queue = document.querySelector("[data-booking-queue]");
    if (queue) {
        try {
            const saved = JSON.parse(sessionStorage.getItem("booking-queue-return"));
            sessionStorage.removeItem("booking-queue-return");
            if (saved?.url === location.pathname + location.search) {
                queue.querySelector("input[type=search]")?.focus({preventScroll: true});
                window.scrollTo(0, saved.scroll);
            }
        } catch { /* Queue navigation still works when browser storage is unavailable. */ }
    }

    drawer.addEventListener("submit", async (event) => {
        const form = event.target;
        if (!form.matches("[data-booking-decision]")) return;
        event.preventDefault();
        if (deciding) return;
        const controller = request;
        const data = new FormData(form, event.submitter);
        if (queue) data.set("queue_return", location.pathname + location.search);
        const button = event.submitter;
        const error = form.querySelector("[data-decision-error]");
        error.hidden = true;
        if (button) button.disabled = true;
        deciding = true;
        try {
            const response = await fetch(form.action, {
                method: "POST", body: data, mode: "same-origin",
                headers: {"X-Record-Drawer": "booking-decision"},
            });
            if (response.ok && response.status !== 202 && !response.redirected) {
                const {location: target} = await response.json();
                if (queue) {
                    try {
                        sessionStorage.setItem("booking-queue-return", JSON.stringify({
                            url: target, scroll: window.scrollY,
                        }));
                    } catch { /* The validated queue URL still preserves filters. */ }
                }
                window.location.assign(target);
                return;
            }
            if (request !== controller || !drawer.open) return;
            if (response.status === 202 || response.status === 422) {
                const html = new DOMParser().parseFromString(await response.text(), "text/html");
                const replacement = html.querySelector("template[data-booking-decision-result]")
                    ?.content.firstElementChild;
                if (replacement) {
                    form.closest("details").replaceWith(replacement);
                    const invalid = replacement.querySelector("[aria-invalid=true]:not([type=hidden])");
                    (invalid || replacement.querySelector("[data-form-error]") ||
                        replacement.querySelector("summary")).focus();
                    return;
                }
            }
            error.textContent = "This decision could not be saved. Open full details to check the current booking and your access.";
            error.hidden = false;
        } catch {
            error.textContent = "Could not verify the result. Check the current booking before trying again.";
            error.hidden = false;
        } finally {
            deciding = false;
            if (button) button.disabled = false;
        }
    });

    close.addEventListener("click", () => drawer.close());
    drawer.addEventListener("click", (event) => {
        if (event.target.closest("[data-housing-dismiss]")) {
            event.preventDefault();
            drawer.close();
            return;
        }
        if (event.target !== drawer) return;
        const bounds = drawer.getBoundingClientRect();
        if (event.clientX < bounds.left || event.clientX >= bounds.right ||
            event.clientY < bounds.top || event.clientY >= bounds.bottom) drawer.close();
    });
    drawer.addEventListener("keydown", (event) => {
        if (event.key !== "Tab" || event.defaultPrevented) return;
        const stops = [...drawer.querySelectorAll(
            "a[href], button, input, select, textarea, summary, [contenteditable], [tabindex]"
        )].filter(element => !element.matches(":disabled") &&
            element.getClientRects().length && element.tabIndex >= 0);
        const first = stops[0];
        const last = stops.at(-1);
        if (event.shiftKey && document.activeElement === first) {
            event.preventDefault();
            last?.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
            event.preventDefault();
            first?.focus();
        }
    });
    drawer.addEventListener("close", () => {
        request?.abort();
        request = null;
        body.replaceChildren();
        footer.replaceChildren();
        footer.hidden = true;
        document.documentElement.classList.remove("dms-drawer-open");
        trigger?.focus({preventScroll: true});
        trigger = null;
    });

    document.addEventListener("click", async (event) => {
        const link = event.target.closest("a[data-record-drawer]");
        if (!link || event.defaultPrevented || event.button !== 0 || event.ctrlKey ||
            event.metaKey || event.shiftKey || event.altKey || link.origin !== location.origin) return;
        if (drawer.open || request || document.querySelector(".modal.show, .offcanvas.show, dialog[open]")) return;
        const type = types.get(link.dataset.recordDrawer);
        if (!type) return;

        const controller = new AbortController();
        title.textContent = type.title;
        close.setAttribute("aria-label", "Close " + type.title.toLowerCase());
        drawer.dataset.recordType = type.key;
        footer.hidden = true;
        try {
            drawer.showModal();
        } catch {
            return;
        }
        event.preventDefault();
        trigger = link;
        request = controller;
        document.documentElement.classList.add("dms-drawer-open");
        const loading = document.createElement("p");
        loading.setAttribute("role", "status");
        loading.textContent = "Loading " + type.title.toLowerCase() + "…";
        body.replaceChildren(loading);
        try {
            const response = await fetch(link.href, {
                headers: {"X-Record-Drawer": type.key},
                mode: "same-origin",
                signal: controller.signal,
            });
            if ((!response.ok && !(type.key === "housing-action" && response.status === 409)) || response.redirected ||
                !response.headers.get("Content-Type")?.includes("text/html")) throw new Error();
            const html = new DOMParser().parseFromString(await response.text(), "text/html");
            const fragment = html.querySelector(type.fragment)?.content;
            const content = fragment?.querySelector(type.body);
            const actions = fragment?.querySelector(type.footer);
            if (!content || !actions) throw new Error();
            if (request !== controller || !drawer.open) return;
            body.replaceChildren(content);
            footer.replaceChildren(actions);
            footer.hidden = false;
        } catch {
            if (controller.signal.aborted || request !== controller || !drawer.open) return;
            const message = document.createElement("p");
            message.setAttribute("role", "alert");
            message.textContent = "The record preview could not load.";
            const fallback = document.createElement("a");
            fallback.className = "btn btn-outline-primary";
            fallback.href = link.href;
            fallback.textContent = "Open full details";
            body.replaceChildren(message, fallback);
        }
    });
})();
