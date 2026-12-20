(() => {
    const main = document.getElementById("main-content");
    const loading = document.getElementById("directory-loading");
    const formSelector = "form[data-directory-filters]";
    if (!main?.querySelector(formSelector) || !loading || !window.fetch) return;
    document.documentElement.classList.add("dms-directory-filters");

    let pending;
    let timer;

    function filterUrl(form, changedField) {
        const url = new URL(form.action);
        const data = new FormData(form);
        for (const field of form.elements) {
            if (changedField && field.dataset.filterParent?.split(" ").includes(changedField)) {
                data.delete(field.name);
            }
        }
        data.delete("page");
        url.search = new URLSearchParams([...data].filter(([, value]) => value.trim()));
        return url;
    }

    function cancel() {
        clearTimeout(timer);
        pending?.abort();
        pending = null;
        loading.textContent = "";
        main.removeAttribute("aria-busy");
    }

    async function load(url, {restore = false} = {}) {
        cancel();
        if (!restore && url.href === location.href) return;
        const controller = new AbortController();
        pending = controller;
        loading.textContent = "Loading results…";
        main.setAttribute("aria-busy", "true");
        try {
            const response = await fetch(url, {mode: "same-origin", signal: controller.signal});
            if (!response.ok || response.redirected) throw new Error();
            const doc = new DOMParser().parseFromString(await response.text(), "text/html");
            const result = doc.getElementById(main.id);
            if (!result?.querySelector(formSelector)) throw new Error();
            if (pending !== controller) return;

            const active = document.activeElement;
            const id = main.contains(active) && active.id;
            const selection = active instanceof HTMLInputElement &&
                [active.selectionStart, active.selectionEnd, active.selectionDirection];
            const wasEnhanced = active.matches(".dms-select-input");
            const nativeId = wasEnhanced && active.closest(".dms-select-shell").previousElementSibling?.id;
            const dialogHost = main.querySelector("[data-workspace-dialog-host]");
            const incomingHost = result.querySelector("[data-workspace-dialog-host]");
            if (dialogHost && incomingHost) incomingHost.replaceWith(dialogHost);
            if (!restore) history.pushState(null, "", url);
            main.replaceChildren(...result.childNodes);
            const locationBar = document.querySelector(".dms-topbar-location");
            const nextLocationBar = doc.querySelector(".dms-topbar-location");
            if (locationBar && nextLocationBar) locationBar.replaceChildren(...nextLocationBar.childNodes);
            document.title = doc.title;
            updateIndicators();
            queueMicrotask(() => {
                const replacement = (id && document.getElementById(id)) ||
                    (nativeId && document.getElementById(nativeId));
                if (replacement) {
                    replacement.focus({preventScroll: true});
                    if (!wasEnhanced && selection && selection[0] !== null) {
                        replacement.setSelectionRange(...selection);
                    }
                } else if (id || active.matches("[data-filter-link]")) {
                    main.focus({preventScroll: true});
                }
            });
            loading.textContent = "Results updated.";
        } catch {
            if (pending === controller) location.assign(url);
        } finally {
            if (pending === controller) {
                pending = null;
                main.removeAttribute("aria-busy");
            }
        }
    }

    function updateIndicators() {
        for (const form of main.querySelectorAll(formSelector)) {
            const applied = new URLSearchParams(location.search);
            const indicators = document.createElement("div");
            indicators.className = "dms-filter-indicators";
            for (const field of form.elements) {
                if (!field.name || !applied.get(field.name) || field.dataset.filterScope !== undefined ||
                    field.type === "hidden" || ["checkbox", "radio"].includes(field.type)) continue;
                const label = field.labels?.[0]?.textContent.trim().replace(/:$/, "");
                if (!label) continue;
                const value = field.selectedOptions?.[0]?.text || applied.get(field.name);
                const url = filterUrl(form, field.name);
                url.searchParams.delete(field.name);
                const link = document.createElement("a");
                link.href = url;
                link.dataset.filterLink = "";
                link.className = "dms-status";
                link.textContent = label + ": " + value + " ×";
                link.setAttribute("aria-label", "Remove filter " + label + ": " + value);
                indicators.append(link);
            }
            if (indicators.childElementCount) form.after(indicators);
        }
    }

    main.addEventListener("submit", (event) => {
        if (!event.target.matches(formSelector)) return;
        event.preventDefault();
        load(filterUrl(event.target));
    });
    main.addEventListener("keydown", (event) => {
        const field = event.target;
        if (event.key === "Enter" && !event.isComposing && field.name &&
            field.form?.matches(formSelector) && field.matches("input[type='search'], input[type='text']")) {
            event.preventDefault();
            field.form.requestSubmit();
        }
    });

    main.addEventListener("change", (event) => {
        const field = event.target;
        if (field.form?.matches(formSelector) && field.name &&
            field.matches("select, input[type='checkbox'], input[type='radio']")) {
            load(filterUrl(field.form, field.name));
        }
    });

    function scheduleSearch(event) {
        const field = event.target;
        if (!field.form?.matches(formSelector) || !field.name || event.isComposing ||
            !field.matches("input[type='search'], input[type='text']")) return;
        cancel();
        timer = setTimeout(() => load(filterUrl(field.form)), 350);
    }

    main.addEventListener("input", scheduleSearch);
    main.addEventListener("compositionend", scheduleSearch);
    main.addEventListener("click", (event) => {
        if (event.target.closest("a[data-record-drawer], a[data-workspace-dialog]")) {
            cancel();
            return;
        }
        const link = event.target.closest("a[data-filter-link]");
        if (!link || event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey ||
            event.shiftKey || event.altKey || link.origin !== location.origin) return;
        event.preventDefault();
        load(new URL(link.href));
    });
    window.addEventListener("popstate", () => load(new URL(location.href), {restore: true}));
    updateIndicators();
})();
