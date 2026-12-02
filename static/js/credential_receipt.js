/**
 * Credential receipt interactions.
 *
 * The receipt contains newly issued credentials for an authorized
 * administrator. Never transmit these values to external services
 * or persist them in browser storage.
 */

(() => {
  "use strict";

  const passwordInput = document.getElementById("receiptTemporaryPassword");

  const toggleButton = document.getElementById("toggleReceiptPassword");

  const feedback = document.getElementById("receiptFeedback");

  if (!passwordInput || !toggleButton || !feedback) {
    return;
  }

  function announce(message) {
    feedback.textContent = message;
  }

  function setPasswordVisibility(visible) {
    passwordInput.type = visible ? "text" : "password";

    toggleButton.setAttribute("aria-pressed", String(visible));

    toggleButton.setAttribute(
      "aria-label",
      visible ? "Hide temporary password" : "Show temporary password",
    );

    const icon = toggleButton.querySelector("i");

    if (icon) {
      icon.classList.toggle("bi-eye", !visible);
      icon.classList.toggle("bi-eye-slash", visible);
    }
  }

  // Progressive enhancement: hide the password only after
  // its reveal control is ready to operate.
  setPasswordVisibility(false);
  toggleButton.hidden = false;

  toggleButton.addEventListener("click", () => {
    setPasswordVisibility(passwordInput.type === "password");
  });

  const copyButtons = document.querySelectorAll("[data-copy-target]");

  copyButtons.forEach((button) => {
    const input = document.getElementById(button.dataset.copyTarget);

    if (!(input instanceof HTMLInputElement)) {
      return;
    }

    button.hidden = false;

    button.addEventListener("click", async () => {
      const isPassword = input === passwordInput;
      const label = isPassword ? "Temporary password" : "Institutional ID";

      try {
        if (!navigator.clipboard?.writeText) {
          throw new Error("Clipboard API unavailable.");
        }

        await navigator.clipboard.writeText(input.value);

        announce(`${label} copied to clipboard.`);
      } catch {
        // Clipboard access can fail on non-secure origins
        // or when browser permissions deny access.
        if (isPassword) {
          setPasswordVisibility(true);
        }

        input.focus();
        input.select();

        announce(`${label} selected. Copy it manually.`);
      }
    });
  });

  // Remask the password when the administrator switches tabs.
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      setPasswordVisibility(false);
    }
  });

  // Clear credential values before a cached page is left.
  // This is best-effort browser-side protection, not secure erasure.
  window.addEventListener("pagehide", () => {
    passwordInput.value = "";

    const identifierInput = document.getElementById("receiptInstitutionalId");

    if (identifierInput) {
      identifierInput.value = "";
    }
  });

  // A restored history entry must not be treated as a fresh receipt.
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) {
      copyButtons.forEach((button) => {
        button.disabled = true;
      });

      toggleButton.disabled = true;

      announce("This receipt has been closed. Return to the profile.");
    }
  });
})();
