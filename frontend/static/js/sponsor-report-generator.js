(function () {
  "use strict";

  var form = document.getElementById("monthly-report-generation-form");
  if (!form) return;

  var scope = document.getElementById("report-generation-scope");
  var childGroup = document.getElementById("report-selected-child-group");
  var childSelect = document.getElementById("report-sponsorship");
  var monthInput = document.getElementById("generation-month");
  var demoGroup = document.getElementById("report-demo-group");
  var demoLabel = document.getElementById("report-demo-label");
  var submitButton = document.getElementById("report-generation-submit");
  var progress = document.getElementById("bulk-generation-progress");
  var status = document.getElementById("bulk-generation-status");
  var errors = document.getElementById("bulk-generation-errors");
  var queueLink = document.getElementById("bulk-generation-queue-link");

  function updateFormMode() {
    var bulkMode = scope.value === "all";
    childGroup.hidden = bulkMode;
    childSelect.disabled = bulkMode;
    childSelect.required = !bulkMode;
    demoGroup.hidden = bulkMode;
    submitButton.innerHTML = bulkMode
      ? '<i class="bi bi-magic me-1"></i>Generate all drafts'
      : '<i class="bi bi-magic me-1"></i>Generate draft';

    var selected = childSelect.options[childSelect.selectedIndex];
    if (!bulkMode) {
      var isDemo = Boolean(selected && selected.value && selected.dataset.isDemo === "true");
      demoLabel.textContent = selected && selected.value
        ? (isDemo ? "Demo data" : "Regular data")
        : "Choose a child";
    }
  }

  function queueUrl() {
    var url = new URL(form.dataset.queueUrl, window.location.origin);
    url.searchParams.set("status", "draft");
    url.searchParams.set("month", monthInput.value);
    url.searchParams.set("demo", "all");
    return url.toString();
  }

  scope.addEventListener("change", updateFormMode);
  childSelect.addEventListener("change", updateFormMode);
  updateFormMode();

  form.addEventListener("submit", async function (event) {
    if (scope.value !== "all") return;
    event.preventDefault();

    var options = Array.from(childSelect.options).filter(function (option) {
      return option.value;
    });
    if (!options.length) {
      status.textContent = "There are no active sponsored children to generate reports for.";
      progress.hidden = false;
      return;
    }

    progress.hidden = false;
    errors.replaceChildren();
    errors.hidden = true;
    queueLink.hidden = true;
    submitButton.disabled = true;

    var completed = 0;
    var failed = 0;
    var created = 0;
    var refreshed = 0;
    var skipped = 0;
    var gemini = 0;
    var fallback = 0;
    var nextIndex = 0;
    var csrfToken = form.querySelector('[name="csrfmiddlewaretoken"]').value;

    function updateProgress() {
      status.textContent = "Processed " + completed + " of " + options.length +
        " children · " + (created + refreshed) + " drafts ready, " + skipped +
        " approved reports skipped, " + failed + " failed.";
    }

    async function worker() {
      while (nextIndex < options.length) {
        var option = options[nextIndex++];
        var body = new URLSearchParams({
          csrfmiddlewaretoken: csrfToken,
          sponsorship_id: option.value,
          month: monthInput.value
        });

        try {
          var response = await fetch(form.dataset.bulkUrl, {
            method: "POST",
            credentials: "same-origin",
            headers: { "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8" },
            body: body.toString()
          });
          var result = await response.json();
          if (!response.ok) throw new Error(result.error || "The server rejected this report.");

          if (result.status === "created") created += 1;
          else if (result.status === "refreshed") refreshed += 1;
          else if (result.status === "already_approved") skipped += 1;
          else throw new Error("The server returned an unexpected result.");

          if (result.source === "gemini") gemini += 1;
          else if (result.source === "fallback") fallback += 1;
        } catch (error) {
          failed += 1;
          var item = document.createElement("li");
          item.textContent = option.textContent.trim() + ": " +
            (error && error.message ? error.message : "Could not generate this report.");
          errors.appendChild(item);
          errors.hidden = false;
        }

        completed += 1;
        updateProgress();
      }
    }

    updateProgress();
    await Promise.all([worker(), worker()]);
    submitButton.disabled = false;

    if (failed) {
      status.textContent += " Gemini narratives: " + gemini + "; standard summaries: " + fallback + ".";
      queueLink.href = queueUrl();
      queueLink.hidden = false;
      return;
    }

    window.location.assign(queueUrl());
  });
})();
