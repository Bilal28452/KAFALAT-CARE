(function () {
  "use strict";

  var overlay;
  var dialog;
  var messageList;
  var closeButton;
  var previousFocus = null;
  var seen = new Set();
  var pendingMessages = [];

  function cleanText(value) {
    return String(value || "").replace(/\s+/g, " ").trim();
  }

  function isVisible(node) {
    if (!node || node.hidden) return false;
    var style = window.getComputedStyle(node);
    return style.display !== "none" && style.visibility !== "hidden" && node.getClientRects().length > 0;
  }

  function addMessage(value) {
    var message = cleanText(value);
    if (!message || seen.has(message)) return;
    seen.add(message);
    if (!messageList) {
      pendingMessages.push(message);
      return;
    }
    appendMessage(message);
  }

  function appendMessage(message) {
    var item = document.createElement("li");
    item.textContent = message;
    messageList.appendChild(item);
    openOverlay();
  }

  function openOverlay() {
    if (!overlay || !messageList.children.length) return;
    if (overlay.hidden) previousFocus = document.activeElement;
    overlay.hidden = false;
    overlay.setAttribute("aria-hidden", "false");
    document.body.classList.add("kc-error-open");
    window.requestAnimationFrame(function () {
      if (!overlay.hidden && closeButton) closeButton.focus();
    });
  }

  function closeOverlay() {
    if (!overlay) return;
    overlay.hidden = true;
    overlay.setAttribute("aria-hidden", "true");
    document.body.classList.remove("kc-error-open");
    seen.clear();
    if (messageList) messageList.replaceChildren();
    if (previousFocus && typeof previousFocus.focus === "function") previousFocus.focus();
    previousFocus = null;
  }

  function extractContent(node) {
    var content = node.querySelector(".alert-content") || node;
    var copy = content.cloneNode(true);
    var heading = copy.querySelector("strong");
    if (heading) heading.remove();
    return cleanText(copy.textContent);
  }

  function isInlineValidationMessage(message) {
    var text = cleanText(message);
    return /^(please correct\b.*\berrors?\b|please (enter|fill in|choose|select|provide|explain)\b|please check the leave decision\b|enter\b|choose a valid\b|select\b)/i.test(text);
  }

  function scanNode(root) {
    if (!root || root.nodeType !== 1 || (overlay && overlay.contains(root))) return;

    var candidates = [];
    if (root.matches("[data-kc-django-message], [data-kc-admin-message], [data-kc-global-error]")) {
      candidates.push(root);
    }
    root.querySelectorAll("[data-kc-django-message], [data-kc-admin-message], [data-kc-global-error]").forEach(function (node) {
      candidates.push(node);
    });

    candidates.forEach(function (node) {
      if (!isVisible(node)) return;
      if (node.hasAttribute("data-kc-django-message") || node.hasAttribute("data-kc-admin-message")) {
        var tags = (node.getAttribute("data-kc-message-tags") || "").toLowerCase().split(/\s+/);
        if (!tags.some(function (tag) { return tag === "error" || tag === "danger"; })) return;
        var message = extractContent(node);
        // Keep form-validation guidance beside the form. The modal is for
        // application-level failures, not missing or invalid field values.
        if (isInlineValidationMessage(message)) return;
        addMessage(message);
        node.remove();
        return;
      }
      addMessage(node.getAttribute("data-kc-global-error") || node.textContent);
    });
  }

  function scanPage() {
    var pageError = document.querySelector("[data-kc-page-error]");
    if (pageError) {
      var title = cleanText(pageError.getAttribute("data-error-title"));
      var message = cleanText(pageError.getAttribute("data-error-message"));
      var titleNode = document.getElementById("kc-error-title");
      if (titleNode && title) titleNode.textContent = title;
      addMessage(message || "The request could not be completed. Please try again.");
    }
    scanNode(document.body);
  }

  function reportUnexpectedError() {
    addMessage("An unexpected error occurred. Refresh the page and try again.");
  }

  document.addEventListener("DOMContentLoaded", function () {
    overlay = document.getElementById("kc-error-overlay");
    if (!overlay) return;
    dialog = overlay.querySelector(".kc-error-dialog");
    messageList = document.getElementById("kc-error-message-list");
    closeButton = document.getElementById("kc-error-close");
    pendingMessages.splice(0).forEach(appendMessage);

    overlay.querySelectorAll("[data-kc-error-dismiss]").forEach(function (button) {
      button.addEventListener("click", closeOverlay);
    });
    document.addEventListener("keydown", function (event) {
      if (overlay.hidden) return;
      if (event.key === "Escape") {
        closeOverlay();
      } else if (event.key === "Tab" && dialog) {
        var focusable = dialog.querySelectorAll("button:not([disabled]), a[href], [tabindex]:not([tabindex='-1'])");
        if (!focusable.length) return;
        var first = focusable[0];
        var last = focusable[focusable.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }
    });

    scanPage();

    if (window.MutationObserver) {
      var observer = new MutationObserver(function (records) {
        records.forEach(function (record) {
          if (record.type === "characterData") {
            scanNode(record.target.parentElement);
          } else {
            scanNode(record.target);
            record.addedNodes.forEach(function (node) { scanNode(node); });
          }
        });
      });
      observer.observe(document.body, {
        attributes: true,
        attributeFilter: ["data-kc-global-error", "data-kc-message-tags", "hidden", "aria-hidden"],
        childList: true,
        characterData: true,
        subtree: true
      });
    }
  });

  window.addEventListener("error", reportUnexpectedError);
  window.addEventListener("unhandledrejection", reportUnexpectedError);

})();
