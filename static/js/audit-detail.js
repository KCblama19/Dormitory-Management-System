(() => {
    const dialog = document.getElementById("auditDetail");
    if (!dialog || !window.bootstrap?.Modal) return;

    const modal = bootstrap.Modal.getOrCreateInstance(dialog);
    const title = dialog.querySelector(".modal-title");
    const body = dialog.querySelector(".modal-body");
    const close = dialog.querySelector(".btn-close");
    let trigger;
    let request;

    document.addEventListener("click", async (event) => {
        const link = event.target.closest("a[data-audit-detail]");
        if (!link || event.defaultPrevented || event.button !== 0 ||
            event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;

        event.preventDefault();
        request?.abort();
        const pending = new AbortController();
        request = pending;
        try {
            const response = await fetch(link.href, { signal: pending.signal });
            if (!response.ok) throw new Error("Audit detail unavailable");
            const page = new DOMParser().parseFromString(await response.text(), "text/html");
            const record = page.getElementById("auditRecord");
            const heading = page.querySelector("main h1");
            if (!record || !heading) throw new Error("Audit detail unavailable");
            if (pending.signal.aborted) return;
            trigger = link;
            title.textContent = heading.textContent;
            body.replaceChildren(record);
            modal.show(link);
        } catch (error) {
            if (!pending.signal.aborted) window.location.assign(link.href);
        }
    });

    dialog.addEventListener("shown.bs.modal", () => close.focus());
    dialog.addEventListener("hidden.bs.modal", () => {
        body.replaceChildren();
        trigger?.focus();
    });
})();
