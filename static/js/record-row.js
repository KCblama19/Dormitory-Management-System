(() => {
    document.documentElement.classList.add("dms-record-rows");
    const interactive = "a, button, input, select, textarea, label, summary, details, form, " +
        "[contenteditable], [tabindex], [role='button'], [role='link'], [data-row-ignore]";

    document.addEventListener("click", (event) => {
        const target = event.target;
        if (!(target instanceof Element) || event.defaultPrevented || event.button !== 0 ||
            event.ctrlKey || event.metaKey || event.shiftKey || event.altKey ||
            !window.getSelection()?.isCollapsed) return;
        const row = target.closest("tr[data-record-row]");
        const control = target.closest(interactive);
        if (!row || target.closest("tr") !== row || (control && row.contains(control))) return;
        row.querySelector("a[data-record-link][href]")?.click();
    });
})();
