const sidebar = document.querySelector("#workspaceSidebar");
const toggles = [...sidebar.querySelectorAll("[data-sidebar-toggle]")];
const navigation = sidebar.querySelector(".dms-sidebar-navigation");
const navLinks = [...navigation.querySelectorAll("a[href]")];
const activeLink = navLinks.find(link => link.hasAttribute("aria-current"));
const root = document.documentElement;
const desktop = matchMedia("(min-width: 992px)");

function syncSidebar() {
    const collapsed = root.classList.contains("dms-sidebar-collapsed");
    for (const toggle of toggles) toggle.setAttribute("aria-expanded", String(!collapsed));
    for (const link of navLinks) {
        const showTooltip = desktop.matches && collapsed;
        if (window.bootstrap?.Tooltip) {
            if (showTooltip) {
                bootstrap.Tooltip.getOrCreateInstance(link, {
                    title: link.textContent.trim(),
                    placement: "right",
                    container: "body",
                });
            } else {
                bootstrap.Tooltip.getInstance(link)?.dispose();
            }
        } else if (showTooltip) {
            link.title = link.textContent.trim();
        } else {
            link.removeAttribute("title");
        }
    }
    if (desktop.matches && activeLink) {
        const viewport = navigation.getBoundingClientRect();
        const active = activeLink.getBoundingClientRect();
        // Reveal the current page within navigation without moving the document.
        if (active.top < viewport.top) navigation.scrollTop += active.top - viewport.top;
        else if (active.bottom > viewport.bottom) navigation.scrollTop += active.bottom - viewport.bottom;
    }
}

for (const toggle of toggles) {
    toggle.hidden = false;
    toggle.addEventListener("click", () => {
        const collapsed = root.classList.toggle("dms-sidebar-collapsed");
        try { localStorage.setItem("dms-sidebar-collapsed", String(collapsed)); } catch {}
        syncSidebar();
        toggles[collapsed ? 1 : 0].focus({preventScroll: true});
    });
}
desktop.addEventListener("change", syncSidebar);
syncSidebar();

const jump = document.querySelector(".dms-workspace-jump");
const search = jump.querySelector("input");
const results = jump.querySelector("ul");
const announcement = jump.querySelector("[role=status]");
const destinations = navLinks.map(link => ({
    url: link.href,
    label: link.textContent.trim(),
    group: link.closest(".dms-nav-group")?.querySelector(".dms-nav-heading").textContent.trim() || "",
}));
let matches = [];
let selected = -1;
jump.hidden = false;

function closeJump() {
    results.hidden = true;
    search.setAttribute("aria-expanded", "false");
    search.removeAttribute("aria-activedescendant");
    announcement.textContent = "";
}
function selectResult(index) {
    selected = index;
    const active = results.children[index];
    for (const item of results.children) item.setAttribute("aria-selected", String(item === active));
    search.setAttribute("aria-activedescendant", active.id);
    active.scrollIntoView({block: "nearest"});
}
function showResults() {
    const query = search.value.toLocaleLowerCase().trim();
    matches = destinations.filter(({label, group}) =>
        (label + " " + group).toLocaleLowerCase().includes(query)
    ).slice(0, 8);
    selected = -1;
    search.removeAttribute("aria-activedescendant");
    results.replaceChildren();
    matches.forEach(({label, group, url}, index) => {
        const item = document.createElement("li");
        const category = document.createElement("small");
        item.id = "workspace-jump-option-" + index;
        item.setAttribute("role", "option");
        item.setAttribute("aria-selected", "false");
        item.textContent = label;
        category.textContent = group;
        item.append(category);
        item.addEventListener("pointerdown", event => event.preventDefault());
        item.addEventListener("click", () => location.assign(url));
        results.append(item);
    });
    if (!matches.length) {
        const empty = document.createElement("li");
        empty.setAttribute("role", "presentation");
        empty.textContent = "No matching pages";
        results.append(empty);
    }
    results.hidden = false;
    search.setAttribute("aria-expanded", "true");
    announcement.textContent = matches.length ? matches.length + " matching pages" : "No matching pages";
}
search.addEventListener("focus", showResults);
search.addEventListener("input", showResults);
search.addEventListener("blur", closeJump);
search.addEventListener("keydown", event => {
    if (event.key === "Escape") {
        closeJump();
        return;
    }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        if (results.hidden) showResults();
        if (matches.length) {
            const step = event.key === "ArrowDown" ? 1 : -1;
            selectResult(selected < 0 && step < 0 ? matches.length - 1 :
                (selected + step + matches.length) % matches.length);
        }
    }
    if (event.key === "Enter" && !results.hidden && matches.length) {
        event.preventDefault();
        location.assign(matches[Math.max(selected, 0)].url);
    }
});

const notifications = document.querySelector(".dms-notification-menu");
if (notifications) {
    const toggle = notifications.querySelector("summary");
    notifications.addEventListener("keydown", (event) => {
        if (event.key === "Escape" && notifications.open) {
            event.preventDefault();
            notifications.open = false;
            toggle.focus();
        }
    });
    document.addEventListener("click", (event) => {
        if (!notifications.contains(event.target)) notifications.open = false;
    });
}

const account = document.querySelector(".dms-account-menu");
document.addEventListener("click", event => {
    if (!account.contains(event.target)) account.open = false;
});
account.addEventListener("keydown", event => {
    if (event.key === "Escape" && account.open) {
        account.open = false;
        account.querySelector("summary").focus();
    }
});

const dialogHost = document.querySelector("[data-workspace-dialog-host]");
if (dialogHost && window.bootstrap) {
    function openDialog(trigger) {
        const dialog = dialogHost.querySelector(".modal");
        if (!dialog) return false;
        const modal = bootstrap.Modal.getOrCreateInstance(dialog);
        dialog.addEventListener("shown.bs.modal", () => {
            const target = dialog.querySelector("[data-form-error]") ||
                dialog.querySelector("[aria-invalid=true]") ||
                dialog.querySelector(".modal-body input:not([type=hidden]), .modal-body select, .modal-body textarea") ||
                dialog.querySelector(".modal-footer .btn");
            target?.focus();
        }, {once: true});
        dialog.addEventListener("keydown", event => {
            if (event.key !== "Tab") return;
            const controls = [...dialog.querySelectorAll(
                "a[href], button, input, select, textarea, summary, [tabindex]"
            )].filter(control => control.tabIndex >= 0 && !control.matches(":disabled") &&
                control.getClientRects().length && getComputedStyle(control).visibility === "visible");
            const first = controls[0];
            const last = controls.at(-1);
            if (event.shiftKey && event.target === first) {
                event.preventDefault();
                last.focus();
            } else if (!event.shiftKey && event.target === last) {
                event.preventDefault();
                first.focus();
            }
        });
        dialog.addEventListener("hidden.bs.modal", () => {
            modal.dispose();
            dialog.remove();
            if (trigger) trigger.focus();
            else location.replace(dialogHost.dataset.fallbackUrl);
        }, {once: true});
        modal.show();
        document.querySelector("[data-dialog-fallback]")?.remove();
        return true;
    }

    openDialog();
    let loading = false;
    dialogHost.closest("main").addEventListener("click", async event => {
        const link = event.target.closest("a[data-workspace-dialog]");
        if (!link || event.button !== 0 || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
        event.preventDefault();
        if (loading) return;
        loading = true;
        const url = new URL(link.href);
        if (dialogHost.hasAttribute("data-dialog-origin")) {
            url.searchParams.set("dialog_origin", location.pathname + location.search);
        } else {
            url.searchParams.set("dialog", "1");
        }
        try {
            const response = await fetch(url, {headers: {"X-Workspace-Dialog": "1"}});
            if (!response.ok || response.redirected) throw new Error("Dialog unavailable");
            const fragment = document.createElement("template");
            fragment.innerHTML = await response.text();
            const dialog = fragment.content.querySelector(".modal");
            if (!dialog) throw new Error("Dialog unavailable");
            dialogHost.replaceChildren(dialog);
            openDialog(link);
        } catch {
            location.assign(link.href);
        } finally {
            loading = false;
        }
    });

}

const guardedForms = "[data-workspace-record-form], [data-prevent-repeat-submit]";
document.addEventListener("submit", (event) => {
    const form = event.target;
    if (!form.matches(guardedForms) || event.defaultPrevented) return;
    if (form.dataset.submitting) {
        event.preventDefault();
        return;
    }
    form.dataset.submitting = "true";
    form.setAttribute("aria-busy", "true");
});

window.addEventListener("pageshow", () => {
    for (const form of document.querySelectorAll(`:is(${guardedForms})[data-submitting]`)) {
        delete form.dataset.submitting;
        form.removeAttribute("aria-busy");
    }
});
