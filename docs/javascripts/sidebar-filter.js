// Sidebar live filter for notebook entries.
//
// Injects a search input at the top of the primary sidebar on pages whose
// sidebar lists notebooks (the Notebooks tab). Hides non-matching
// notebook rows as you type, hides a group when all of its notebooks are
// hidden, and opens the groups that hold a match (they fold; clearing the
// box puts each back as it was). Other top-level items (Quickstart, Guides)
// are left alone.

(function () {
  const FILTER_ID = "sidebar-notebook-filter-input";

  function init() {
    const root = document.querySelector(
      ".md-sidebar--primary .md-nav--primary > .md-nav__list",
    );
    if (!root) return;

    // Only inject when the sidebar actually lists notebooks, and only on a
    // page of that section: the mobile drawer carries the whole site's nav,
    // so the links alone would put the box at the top of every page's menu.
    const inSection = /\/notebooks\//.test(location.pathname);
    if (
      !inSection ||
      !root.querySelector('a.md-nav__link[href*="/notebooks/notebook_"]')
    ) {
      const stale = document.getElementById(FILTER_ID);
      if (stale) stale.closest(".sidebar-filter").remove();
      return;
    }

    let input = document.getElementById(FILTER_ID);
    if (!input) {
      const wrap = document.createElement("li");
      wrap.className = "md-nav__item sidebar-filter";
      const inp = document.createElement("input");
      inp.id = FILTER_ID;
      inp.className = "sidebar-filter__input";
      inp.type = "search";
      inp.placeholder = "Filter notebooks…";
      inp.autocomplete = "off";
      inp.spellcheck = false;
      inp.setAttribute("autocorrect", "off");
      wrap.appendChild(inp);
      root.insertBefore(wrap, root.firstChild);
      input = inp;
    }

    // Collect every notebook entry grouped by the innermost group that holds
    // it: a folding group is a nested item with a toggle of its own.
    const groups = [];
    for (const section of root.querySelectorAll("li.md-nav__item--nested")) {
      const list = section.querySelector(":scope > nav > ul.md-nav__list");
      if (!list) continue;
      const items = Array.from(list.children).filter(
        (li) =>
          !li.classList.contains("md-nav__item--nested") &&
          li.querySelector('a.md-nav__link[href*="/notebooks/notebook_"]'),
      );
      if (!items.length) continue;
      const toggle = section.querySelector(":scope > input.md-nav__toggle");
      groups.push({ section, items, toggle, wasOpen: toggle ? toggle.checked : true });
    }
    if (!groups.length) return;

    let filtering = false;
    function apply() {
      const q = input.value.trim().toLowerCase();
      // Remember how each group stood before the first letter was typed.
      if (q && !filtering) {
        for (const group of groups) group.wasOpen = group.toggle ? group.toggle.checked : true;
      }
      for (const { section, items, toggle, wasOpen } of groups) {
        let anyVisible = false;
        for (const li of items) {
          const text = (li.textContent || "").toLowerCase();
          const match = !q || text.includes(q);
          li.style.display = match ? "" : "none";
          if (match) anyVisible = true;
        }
        section.style.display = anyVisible ? "" : "none";
        if (toggle) {
          if (q) toggle.checked = anyVisible;
          else if (filtering) toggle.checked = wasOpen;
        }
      }
      filtering = Boolean(q);
    }

    if (!input.dataset.bound) {
      input.addEventListener("input", apply);
      input.addEventListener("keydown", (ev) => {
        if (ev.key === "Escape") {
          input.value = "";
          apply();
          input.blur();
        }
      });
      input.dataset.bound = "1";
    }
    apply();
  }

  // mkdocs Material with navigation.instant swaps content via pjax —
  // listen for the theme's content-swap event so the filter rebinds.
  if (typeof document$ !== "undefined" && document$.subscribe) {
    document$.subscribe(() => init());
  } else if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
