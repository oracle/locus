// Terminal recordings (figure.locus-term > video).
//
// The recording plays by itself, muted and in a loop, so a person needs a way
// to stop it: this adds a Pause / Play button to the window bar. Where the
// system asks for reduced motion the recording does not start by itself and
// the poster stays up until Play is pressed. A recording that is scrolled out
// of view is paused and picks up again when it comes back, unless a person
// paused it. Re-runs on Material's instant-navigation page changes.

(function () {
  const still = window.matchMedia("(prefers-reduced-motion: reduce)");

  function setUp(figure) {
    const video = figure.querySelector("video");
    const bar = figure.querySelector(".locus-term__bar");
    if (!video || !bar || figure.dataset.player) return;
    figure.dataset.player = "1";

    const button = document.createElement("button");
    button.type = "button";
    button.className = "locus-term__toggle";
    bar.removeAttribute("aria-hidden");
    bar.appendChild(button);

    let byPerson = false; // paused by the person, not by scrolling away
    function label() {
      const paused = video.paused;
      button.textContent = paused ? "Play" : "Pause";
      button.setAttribute("aria-label", paused ? "Play the recording" : "Pause the recording");
    }
    function play() {
      const started = video.play();
      if (started && typeof started.catch === "function") started.catch(label);
    }

    button.addEventListener("click", function () {
      if (video.paused) {
        byPerson = false;
        play();
      } else {
        byPerson = true;
        video.pause();
      }
    });
    video.addEventListener("play", label);
    video.addEventListener("pause", label);

    if (still.matches) {
      byPerson = true;
      video.removeAttribute("autoplay");
      video.pause();
    }
    label();

    if ("IntersectionObserver" in window) {
      new IntersectionObserver(
        function (entries) {
          entries.forEach(function (entry) {
            if (byPerson) return;
            if (entry.isIntersecting) play();
            else video.pause();
          });
        },
        { threshold: 0.25 }
      ).observe(video);
    }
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
