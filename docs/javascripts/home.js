// The home pages (stylesheets/home.css).
//
// The strip under the hero's code moves: the run passes from one agent to the
// next and waits at the gate. The movement is CSS, and it stands still where
// the system asks for reduced motion. This script adds one thing: a Pause
// button beside the strip's label, for a person who wants it to stand still.
// Re-runs on Material's instant-navigation page changes.

(function () {
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");

  function setUp(pipe) {
    const foot = pipe.closest(".lh-win__foot");
    const label = foot && foot.querySelector(".lh-win__label");
    if (!label || pipe.dataset.pausable || reduced.matches) return;
    pipe.dataset.pausable = "1";

    const button = document.createElement("button");
    button.type = "button";
    button.className = "lh-pause";
    label.appendChild(button);

    function show() {
      const paused = pipe.dataset.paused === "1";
      button.textContent = paused ? "Play" : "Pause";
      button.setAttribute("aria-label", paused ? "Play the animation" : "Pause the animation");
    }

    button.addEventListener("click", function () {
      if (pipe.dataset.paused === "1") delete pipe.dataset.paused;
      else pipe.dataset.paused = "1";
      show();
    });
    show();
  }

  function apply() {
    document.querySelectorAll(".lh-pipe").forEach(setUp);
  }

  if (window.document$ && typeof window.document$.subscribe === "function") {
    window.document$.subscribe(apply);
  } else {
    document.addEventListener("DOMContentLoaded", apply);
  }
})();
