(() => {
    const summary = document.querySelector(".booking-summary");
    const header = document.querySelector(".dms-workspace-header");
    if (!summary || !header || !window.ResizeObserver) return;

    const adjustPosition = () => {
        const headerHeight = header.offsetHeight;
        summary.style.setProperty("--booking-header-height", `${headerHeight}px`);
        const availableHeight = window.innerHeight - headerHeight - 40;
        summary.toggleAttribute("data-fits-viewport", summary.offsetHeight <= availableHeight);
    };
    const observer = new ResizeObserver(adjustPosition);
    observer.observe(summary);
    observer.observe(header);
    window.addEventListener("resize", adjustPosition);
    adjustPosition();
})();
