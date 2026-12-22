// Terminal recordings (figure.locus-term > video).
//
// A recording plays once, muted, when it comes into view, and rests on its
// last frame. This adds what a person needs around that: a Pause / Play
// button in the window bar that becomes Replay at the end, a Replay button
// over the last frame, and a thin line that shows how far the recording is.
// Where the system asks for reduced motion the recording does not start by
// itself: the poster stays up until Play is pressed. A recording scrolled
// out of view is paused and picks up when it comes back, unless a person
// paused it or it has finished. Re-runs on Material's instant-navigation
// page changes.

(function () {
  const still = window.matchMedia("(prefers-reduced-motion: reduce)");

  function setUp(figure) {
    const video = figure.querySelector("video");
    const bar = figure.querySelector(".locus-term__bar");
    if (!video || !bar || figure.dataset.player) return;
    figure.dataset.player = "1";
    video.loop = false;

    const button = document.createElement("button");
    button.type = "button";
    button.className = "locus-term__toggle";
    bar.removeAttribute("aria-hidden");
    bar.appendChild(button);

    const again = document.createElement("button");
    again.type = "button";
    again.className = "locus-term__again";
    again.textContent = "Replay";
    again.setAttribute("aria-label", "Play the recording again");
    figure.appendChild(again);

    const progress = document.createElement("div");
    progress.className = "locus-term__progress";
    progress.setAttribute("aria-hidden", "true");
    const line = document.createElement("i");
    progress.appendChild(line);
    video.insertAdjacentElement("afterend", progress);

    let byPerson = false; // paused by the person, not by scrolling away

    function show() {
      const state = video.ended ? "ended" : video.paused ? "paused" : "playing";
      figure.dataset.state = state;
      const text = { ended: "Replay", paused: "Play", playing: "Pause" }[state];
      const say = {
        ended: "Play the recording again",
        paused: "Play the recording",
        playing: "Pause the recording",
      }[state];
      button.textContent = text;
      button.setAttribute("aria-label", say);
    }
    function play() {
      const started = video.play();
      if (started && typeof started.catch === "function") started.catch(show);
    }
    function replay() {
      byPerson = false;
      video.currentTime = 0;
      play();
    }

    button.addEventListener("click", function () {
      if (video.ended) {
        replay();
      } else if (video.paused) {
        byPerson = false;
        play();
      } else {
        byPerson = true;
        video.pause();
      }
    });
    again.addEventListener("click", replay);
    video.addEventListener("play", show);
    video.addEventListener("pause", show);
    video.addEventListener("ended", show);
    video.addEventListener("timeupdate", function () {
      if (video.duration) line.style.width = (100 * video.currentTime) / video.duration + "%";
    });

    if (still.matches) {
      byPerson = true;
      video.removeAttribute("autoplay");
      video.pause();
    }
    show();

    if ("IntersectionObserver" in window) {
      new IntersectionObserver(
        function (entries) {
          entries.forEach(function (entry) {
            if (byPerson || video.ended) return;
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
