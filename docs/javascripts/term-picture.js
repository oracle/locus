// Terminal recordings (figure.locus-term > picture).
//
// A recording is an animated image. It starts by itself in every browser,
// with nothing to press, and begins again when it has ended. Where the
// system asks for reduced motion, the picture element shows the still frame
// instead: that needs no script.
//
// This script adds one thing: a Pause button in the window bar, for a person
// who wants the picture to stand still. Paused, the frame shows the still
// (the screen the recording opens on, with the request typed), and the button
// says Play. Re-runs on Material's instant-navigation page changes.

(function () {
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");

  function setUp(figure) {
    const picture = figure.querySelector("picture");
    const bar = figure.querySelector(".locus-term__bar");
    const image = picture && picture.querySelector("img");
    const moving = picture && picture.querySelector("source[type]");
    if (!image || !moving || !bar || figure.dataset.pausable || reduced.matches) return;
    figure.dataset.pausable = "1";

    const button = document.createElement("button");
    button.type = "button";
    button.className = "locus-term__toggle";
    bar.removeAttribute("aria-hidden");
    bar.appendChild(button);

    let still = null; // the still frame, made the first time it is asked for

    function show() {
      const paused = figure.dataset.paused === "1";
      button.textContent = paused ? "Play" : "Pause";
      button.setAttribute("aria-label", paused ? "Play the recording" : "Pause the recording");
    }

    button.addEventListener("click", function () {
      if (figure.dataset.paused === "1") {
        delete figure.dataset.paused;
      } else {
        if (!still) {
          still = new Image();
          still.className = "locus-term__screen locus-term__still";
          still.alt = image.alt;
          still.width = image.width;
          still.height = image.height;
          // The img inside the picture names the still: it is what a browser
          // without the animated format shows.
          still.src = image.getAttribute("src");
          picture.insertAdjacentElement("afterend", still);
        }
        figure.dataset.paused = "1";
      }
      show();
    });
    show();
  }

  function apply() {
    document.querySelectorAll("figure.locus-term").forEach(setUp);
  }

  if (window.document$ && typeof window.document$.subscribe === "function") {
    window.document$.subscribe(apply);
  } else {
    document.addEventListener("DOMContentLoaded", apply);
  }
})();
