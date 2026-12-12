try {
    document.documentElement.classList.toggle(
        "dms-sidebar-collapsed", localStorage.getItem("dms-sidebar-collapsed") === "true"
    );
} catch {
    // Use the expanded default if storage is unavailable.
}
