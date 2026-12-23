// Search opens with Command K on a Mac and Control K elsewhere, beside the
// keys Material already answers to (/, S and F). The key drawn in the search
// field (overrides/partials/header.html) names the one for this machine.
(function () {
  const mac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);

  function label() {
    document.querySelectorAll(".locus-search__key").forEach((key) => {
      key.textContent = mac ? "\u2318K" : "Ctrl K";
    });
  }

  document.addEventListener("keydown", (event) => {
    if (event.key.toLowerCase() !== "k" || !(mac ? event.metaKey : event.ctrlKey)) return;
    const toggle = document.getElementById("__search");
    const input = document.querySelector(".md-search__input");
    if (!toggle || !input) return;
    event.preventDefault();
    toggle.checked = true;
    toggle.dispatchEvent(new Event("change"));
    input.focus();
  });

  // Material swaps the page on instant navigation; the header is kept, and
  // document$ fires again for each page.
  if (window.document$ && typeof window.document$.subscribe === "function") {
    window.document$.subscribe(label);
  } else {
    document.addEventListener("DOMContentLoaded", label);
  }
})();
