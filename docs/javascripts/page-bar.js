// The bar under the header on phones and tablets (overrides/main.html):
// its "On this page" list closes when a heading is chosen, on a press
// outside it and on Escape, so it never stays open over the text.
(function () {
  function closeAll(except) {
    document.querySelectorAll(".locus-pagebar__toc[open]").forEach((box) => {
      if (box !== except) box.removeAttribute("open");
    });
  }

  document.addEventListener("click", (event) => {
    const box = event.target.closest(".locus-pagebar__toc");
    if (box && event.target.closest("a")) closeAll();
    else closeAll(box);
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeAll();
  });
})();
