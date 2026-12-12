(() => {
    function focusError(scope) {
        const error = scope.querySelector("[data-form-error]:not([hidden])") ||
            [...scope.querySelectorAll("[aria-invalid=true]")].find(field => field.getClientRects().length);
        if (error?.getClientRects().length) error.focus();
    }

    focusError(document);
    document.addEventListener("shown.bs.modal", event => focusError(event.target));
    document.addEventListener("click", event => {
        const link = event.target.closest(".dms-error-summary a[href^='#']");
        if (!link) return;
        const field = document.getElementById(link.hash.slice(1));
        const control = field?.hidden ? document.getElementById(field.id + "-trigger") : field;
        if (!control?.getClientRects().length) return;
        event.preventDefault();
        control.focus();
    });

    for (const stack of document.querySelectorAll(".dms-feedback")) {
        stack.dataset.enhanced = "";
        for (const alert of stack.querySelectorAll("[data-feedback-level]")) {
            const close = alert.querySelector("button");
            close.hidden = false;
            let timer;
            let remaining = 6000;
            let started;
            const timed = ["success", "info"].includes(alert.dataset.feedbackLevel);

            function dismiss() {
                clearTimeout(timer);
                const hadFocus = alert.contains(document.activeElement);
                const next = alert.nextElementSibling || alert.previousElementSibling;
                alert.remove();
                if (!next) stack.remove();
                if (hadFocus) (next?.querySelector("button") || document.querySelector("main"))?.focus();
            }

            function pause() {
                if (!timer) return;
                clearTimeout(timer);
                timer = null;
                remaining -= performance.now() - started;
            }

            function isBeingRead() {
                return alert.matches(":hover") || alert.contains(document.activeElement);
            }

            function resume() {
                if (!timed || timer || isBeingRead()) return;
                started = performance.now();
                timer = setTimeout(() => {
                    timer = null;
                    remaining = 0;
                    if (!isBeingRead()) dismiss();
                }, Math.max(0, remaining));
            }

            close.addEventListener("click", dismiss);
            for (const event of ["mouseenter", "focusin"]) alert.addEventListener(event, pause);
            for (const event of ["mouseleave", "focusout"]) {
                alert.addEventListener(event, () => setTimeout(resume, 0));
            }
            resume();
        }
    }
})();
