// Terminal recordings (figure.locus-term > picture).
//
// A recording is an animated image. It starts by itself, with nothing to
// press, and begins again when it has ended. Where the system asks for
// reduced motion it does not start by itself: the picture element shows the
// still frame, and that needs no script.
//
// This script adds the controls. A button in the window bar reads Pause while
// the recording plays and Play while it stands still. While it stands still,
// by a press on Pause or because the system asks for reduced motion, a Play
// button also stands in the middle of the frame, so that a recording that
// does not move is never a picture with nothing to press. The still is the
// screen the recording opens on, with the request typed. Re-runs on
// Material's instant-navigation page changes.

(function () {
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");

  function setUp(figure) {
    const picture = figure.querySelector("picture");
    const bar = figure.querySelector(".locus-term__bar");
    const image = picture && picture.querySelector("img");
    const moving = picture && picture.querySelector("source[type]");
    if (!image || !moving || !bar || figure.dataset.pausable) return;
    figure.dataset.pausable = "1";

    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "locus-term__toggle";
    bar.removeAttribute("aria-hidden");
    bar.appendChild(toggle);

    let paused = null; // the still frame and its Play button, made when first needed

    function standStill() {
      if (!paused) {
        const still = new Image();
        still.className = "locus-term__screen";
        still.alt = image.alt;
        still.width = image.width;
        still.height = image.height;
        // The img inside the picture names the still: it is what a browser
        // without the animated format shows.
        still.src = image.getAttribute("src");

        const play = document.createElement("button");
        play.type = "button";
        play.className = "locus-term__play";
        play.textContent = "Play";
        play.setAttribute("aria-label", "Play the recording");
        play.addEventListener("click", function () {
          run();
          toggle.focus(); // the button pressed is gone: the one in the bar takes over
        });

        paused = document.createElement("div");
        paused.className = "locus-term__paused";
        paused.append(still, play);
        picture.insertAdjacentElement("afterend", paused);
      }
      figure.dataset.paused = "1";
      show();
    }

    function run() {
      // Where the system asks for reduced motion, the first source of the
      // picture names the still. A person who presses Play has asked for the
      // recording, so that source is taken out of the choice.
      picture.querySelectorAll("source[media]").forEach(function (source) {
        source.media = "not all";
      });
      delete figure.dataset.paused;
      show();
    }

    function show() {
      const still = figure.dataset.paused === "1";
      toggle.textContent = still ? "Play" : "Pause";
      toggle.setAttribute("aria-label", still ? "Play the recording" : "Pause the recording");
    }

    toggle.addEventListener("click", function () {
      if (figure.dataset.paused === "1") run();
      else standStill();
    });

    if (reduced.matches) standStill();
    else show();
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
