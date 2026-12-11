(() => {
    const drawer = document.getElementById("record-drawer");
    if (!drawer?.showModal || !window.fetch) return;
    const body = drawer.querySelector("[data-drawer-body]");
    const footer = drawer.querySelector("[data-drawer-footer]");
    const close = drawer.querySelector("[data-drawer-close]");
    let request;
    let trigger;

    close.addEventListener("click", () => drawer.close());
    drawer.addEventListener("click", (event) => {
        if (event.target === drawer) drawer.close();
    });
    drawer.addEventListener("close", () => {
        request?.abort();
        request = null;
        body.replaceChildren();
        footer.replaceChildren();
        document.documentElement.classList.remove("dms-drawer-open");
        trigger?.focus({preventScroll: true});
        trigger = null;
    });

    document.addEventListener("click", async (event) => {
        const link = event.target.closest("a[data-record-drawer]");
        if (!link || event.defaultPrevented || event.button !== 0 || event.ctrlKey ||
            event.metaKey || event.shiftKey || event.altKey || link.origin !== location.origin) return;
        if (drawer.open || request || document.querySelector(".modal.show, .offcanvas.show, dialog[open]")) return;

        const controller = new AbortController();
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
        loading.textContent = "Loading booking details…";
        body.replaceChildren(loading);
        try {
            const response = await fetch(link.href, {
                headers: {"X-Record-Drawer": "booking"},
                mode: "same-origin",
                signal: controller.signal,
            });
            if (!response.ok || response.redirected ||
                !response.headers.get("Content-Type")?.includes("text/html")) throw new Error();
            const html = new DOMParser().parseFromString(await response.text(), "text/html");
            const ticket = html.querySelector("template[data-booking-ticket]")?.content;
            const content = ticket?.querySelector("[data-ticket-body]");
            const actions = ticket?.querySelector("[data-ticket-footer]");
            if (!content || !actions) throw new Error();
            if (request !== controller || !drawer.open) return;
            body.replaceChildren(content);
            footer.replaceChildren(actions);
        } catch {
            if (!controller.signal.aborted && request === controller && drawer.open) location.assign(link.href);
        }
    });
})();
