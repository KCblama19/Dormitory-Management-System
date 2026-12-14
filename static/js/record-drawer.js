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
    ]);
    let request;
    let trigger;

    close.addEventListener("click", () => drawer.close());
    drawer.addEventListener("click", (event) => {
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
            if (!response.ok || response.redirected ||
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
