// Table filter — reference pages get a search box that hides table rows as the
// reader types. Two shapes:
//
//   * a catalogue page (front matter `table_filter: true`: the event
//     catalogues, the environment variables) gets ONE box above the first
//     table that filters every table on the page and hides a section whose
//     table has no matching rows left, along with headings that introduce no
//     table at all while a query is active;
//   * any other page with a single large table gets a box above that table.
//
// A catalogue page that asks for it (`table_filter: groups`: the slash
// commands, by task) also gets a row of buttons under the box: one for each
// heading of the first table's level that introduces a table, and "All". A
// button shows that group alone, and typing then narrows within it. A table
// under a heading of another level belongs to no group and shows under "All".
//
// Hiding uses a class with `display: none !important`, because the `hidden`
// attribute loses to any author `display` rule. Re-runs on instant-navigation
// page changes via Material's `document$`.

(function () {
  const TABLE_MIN_ROWS = 20;
  const GROUPS_MIN = 3;
  const GROUPS_MAX = 8;
  const HIDDEN = "locus-filter-hidden";

  // Material renders a table as .md-typeset__scrollwrap > .md-typeset__table > table;
  // the outer scroll wrapper is the element that sits among the page's blocks.
  function wrapperOf(table) {
    return table.closest(".md-typeset__scrollwrap") || table.closest(".md-typeset__table") || table;
  }

  function isHeading(el) {
    return /^H[2-4]$/.test(el.tagName);
  }

  function isBoundary(el) {
    return isHeading(el) || el.classList.contains("locus-table-filter") ||
      el.classList.contains("md-typeset__scrollwrap") || el.tagName === "TABLE";
  }

  // The heading that introduces a table, everything between the two, and the
  // notes that follow the table up to the next heading or table.
  function sectionOf(table) {
    const wrapper = wrapperOf(table);
    const block = [wrapper];
    let prev = wrapper.previousElementSibling;
    while (prev && !isBoundary(prev)) {
      block.unshift(prev);
      prev = prev.previousElementSibling;
    }
    if (prev && isHeading(prev)) block.unshift(prev);
    let next = wrapper.nextElementSibling;
    while (next && !isBoundary(next)) {
      block.push(next);
      next = next.nextElementSibling;
    }
    return block;
  }

  // A heading's words, without the permalink sign Material adds to it.
  function labelOf(heading) {
    const copy = heading.cloneNode(true);
    for (const el of copy.querySelectorAll(".headerlink")) el.remove();
    return copy.textContent.trim();
  }

  // The tables to offer as groups: those introduced by a heading of the same
  // level as the first one. None when that is too few or too many to help.
  function groupsOf(sections) {
    const named = [];
    let level = null;
    for (const [table, block] of sections) {
      if (!isHeading(block[0])) continue;
      if (level === null) level = block[0].tagName;
      if (block[0].tagName === level) named.push({ table: table, label: labelOf(block[0]) });
    }
    return named.length >= GROUPS_MIN && named.length <= GROUPS_MAX ? named : [];
  }

  function makeBox(placeholder) {
    const box = document.createElement("div");
    box.className = "locus-table-filter";
    const input = document.createElement("input");
    input.type = "search";
    input.className = "locus-table-filter__input";
    input.setAttribute("aria-label", "Filter the tables on this page");
    input.setAttribute("autocomplete", "off");
    input.setAttribute("spellcheck", "false");
    input.placeholder = placeholder;
    const count = document.createElement("span");
    count.className = "locus-table-filter__count";
    count.setAttribute("aria-live", "polite");
    box.appendChild(input);
    box.appendChild(count);
    return { box: box, input: input, count: count };
  }

  // Heading groups that contain no table (an aside between catalogues) hide
  // while a query is active, so the first visible "result" is never a heading
  // with nothing under it.
  function tablelessGroups(article, owned) {
    const groups = [];
    let group = null;
    for (const el of article.children) {
      if (isHeading(el)) {
        if (group && !group.withTable) groups.push(group.els);
        group = { els: [el], withTable: owned.has(el) };
      } else if (group) {
        group.els.push(el);
        if (owned.has(el) || el.classList.contains("locus-table-filter")) group.withTable = true;
      }
    }
    if (group && !group.withTable) groups.push(group.els);
    return groups;
  }

  function wire(article, tables, anchorBefore, placeholder, pageMode, withGroups) {
    const ui = makeBox(placeholder);
    anchorBefore.parentNode.insertBefore(ui.box, anchorBefore);
    const rows = [];
    const sections = new Map();
    const owned = new Set();
    for (const table of tables) {
      for (const tr of table.querySelectorAll("tbody tr")) {
        rows.push({ el: tr, table: table, text: tr.textContent.toLowerCase() });
      }
      if (pageMode) {
        const block = sectionOf(table);
        sections.set(table, block);
        for (const el of block) owned.add(el);
      }
    }
    const tableless = pageMode ? tablelessGroups(article, owned) : [];
    // The table whose group is shown alone; null shows every group.
    let chosen = null;
    const buttons = [];

    function apply() {
      const q = ui.input.value.trim().toLowerCase();
      const narrowed = Boolean(q) || chosen !== null;
      const alive = new Set();
      let shown = 0;
      for (const row of rows) {
        const match = (!q || row.text.indexOf(q) !== -1) && (chosen === null || row.table === chosen);
        row.el.classList.toggle(HIDDEN, !match);
        if (match) {
          shown += 1;
          alive.add(row.table);
        }
      }
      if (pageMode) {
        for (const [table, block] of sections) {
          const show = !narrowed || alive.has(table);
          for (const el of block) el.classList.toggle(HIDDEN, !show);
        }
        for (const els of tableless) for (const el of els) el.classList.toggle(HIDDEN, narrowed);
      }
      ui.count.textContent = narrowed ? shown + " of " + rows.length : "";
    }

    function addButton(row, label, table) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "locus-table-filter__group";
      button.textContent = label;
      button.setAttribute("aria-pressed", String(table === chosen));
      button.addEventListener("click", function () {
        chosen = table;
        for (const b of buttons) b.el.setAttribute("aria-pressed", String(b.table === chosen));
        apply();
      });
      buttons.push({ el: button, table: table });
      row.appendChild(button);
    }

    const groups = withGroups ? groupsOf(sections) : [];
    if (groups.length) {
      const row = document.createElement("div");
      row.className = "locus-table-filter__groups";
      row.setAttribute("role", "group");
      row.setAttribute("aria-label", "Show one group of tables");
      addButton(row, "All", null);
      for (const group of groups) addButton(row, group.label, group.table);
      ui.box.classList.add("locus-table-filter--groups");
      ui.box.appendChild(row);
    }
    ui.input.addEventListener("input", apply);
    ui.input.addEventListener("keydown", function (event) {
      if (event.key === "Escape") {
        ui.input.value = "";
        apply();
      }
    });
  }

  function init() {
    // The Examples index has its own filter for its lists.
    if (document.querySelector("#notebook-filter-input")) return;
    const article = document.querySelector("article.md-content__inner");
    if (!article || article.querySelector(".locus-table-filter")) return;
    const tables = Array.from(article.querySelectorAll("table"));
    if (!tables.length) return;
    const total = tables.reduce(function (n, t) {
      return n + t.querySelectorAll("tbody tr").length;
    }, 0);
    // A catalogue page opts in with `table_filter: true` in its front matter
    // (overrides/main.html turns that into this meta tag).
    const asked = document.querySelector('meta[name="locus:table-filter"]');
    if (asked && tables.length > 1) {
      const placeholder = "Filter " + total + " rows across " + tables.length + " tables…";
      wire(article, tables, sectionOf(tables[0])[0], placeholder, true, asked.content === "groups");
      return;
    }
    for (const table of tables) {
      const n = table.querySelectorAll("tbody tr").length;
      if (n >= TABLE_MIN_ROWS) wire(article, [table], wrapperOf(table), "Filter " + n + " rows…", false, false);
    }
  }

  if (window.document$ && typeof window.document$.subscribe === "function") {
    window.document$.subscribe(init);
  } else {
    document.addEventListener("DOMContentLoaded", init);
  }
})();
