(() => {
  function addPasswordToggle(input) {
    if (input.dataset.passwordToggleReady === "true") return;
    input.dataset.passwordToggleReady = "true";

    const existingButton = input.nextElementSibling?.matches(".password-toggle")
      ? input.nextElementSibling
      : null;
    const wrapper = document.createElement("div");
    wrapper.className = "password-input-wrap";
    input.parentNode.insertBefore(wrapper, input);
    wrapper.appendChild(input);

    const button = existingButton || document.createElement("button");
    button.type = "button";
    button.classList.add("password-visibility-toggle");
    button.setAttribute("aria-label", "Show password");
    button.setAttribute("aria-pressed", "false");
    button.title = "Show password";
    if (input.id) button.setAttribute("aria-controls", input.id);
    if (!existingButton) {
      button.innerHTML = '<i class="bi bi-eye" aria-hidden="true"></i>';
    }
    wrapper.appendChild(button);

    button.addEventListener("click", () => {
      const isHidden = input.type === "password";
      input.type = isHidden ? "text" : "password";
      const label = isHidden ? "Hide password" : "Show password";
      button.setAttribute("aria-label", label);
      button.setAttribute("aria-pressed", String(isHidden));
      button.title = label;

      const icon = button.querySelector("i");
      if (icon) {
        icon.classList.toggle("bi-eye", !isHidden);
        icon.classList.toggle("bi-eye-slash", isHidden);
      }
    });
  }

  function initializePasswordToggles(root = document) {
    if (root.matches?.('input[type="password"]')) addPasswordToggle(root);
    root.querySelectorAll?.('input[type="password"]').forEach(addPasswordToggle);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => initializePasswordToggles());
  } else {
    initializePasswordToggles();
  }

  // Include password fields added later by dynamic forms.
  new MutationObserver((mutations) => {
    mutations.forEach((mutation) => {
      mutation.addedNodes.forEach((node) => {
        if (node.nodeType === Node.ELEMENT_NODE) initializePasswordToggles(node);
      });
    });
  }).observe(document.documentElement, { childList: true, subtree: true });
})();
