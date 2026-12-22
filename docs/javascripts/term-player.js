// Terminal recordings (figure.locus-term > video).
//
// A recording plays once, muted, the first time a person can see it, and
// rests on its last frame. "Can see it" means the page is the tab in front
// and the recording is on screen: a page opened in a background tab waits,
// and starts from the beginning when the tab is brought forward.
//
// Around that: a Pause / Play button in the window bar that becomes Replay
// at the end, a button over the picture (Replay on the last frame, Play
// where the recording could not start by itself), and a thin line that
// shows how far the recording is.
//
// It does not start by itself where the system asks for reduced motion, or
// where the browser refuses to start a video before the person has done
// something on the page. In the second case it starts with the first click,
// tap or key press anywhere on the page. A recording scrolled out of view is
// paused and picks up when it comes back, unless a person paused it or it
// has finished. Re-runs on Material's instant-navigation page changes.

(function () {
  const still = window.matchMedia("(prefers-reduced-motion: reduce)");
  let players = [];
  let hiddenAtLoad = document.visibilityState === "hidden";

  function setUp(figure) {
    const video = figure.querySelector("video");
    const bar = figure.querySelector(".locus-term__bar");
    if (!video || !bar || figure.dataset.player) return null;
    figure.dataset.player = "1";
    video.loop = false;
    video.autoplay = false; // this script decides when it starts

    const button = document.createElement("button");
    button.type = "button";
    button.className = "locus-term__toggle";
    bar.removeAttribute("aria-hidden");
    bar.appendChild(button);

    const again = document.createElement("button");
    again.type = "button";
    again.className = "locus-term__again";
    figure.appendChild(again);

    const progress = document.createElement("div");
    progress.className = "locus-term__progress";
    progress.setAttribute("aria-hidden", "true");
    const line = document.createElement("i");
    progress.appendChild(line);
    video.insertAdjacentElement("afterend", progress);

    let byPerson = false; // paused by the person, not by scrolling away
    let refused = false; // the browser would not start it without a gesture
    let inView = !("IntersectionObserver" in window);

    const say = {
      ended: "Play the recording again",
      paused: "Play the recording",
      playing: "Pause the recording",
    };

    function show() {
      const state = video.ended ? "ended" : video.paused ? "paused" : "playing";
      figure.dataset.state = state;
      if (state === "playing") {
        refused = false;
        delete figure.dataset.held;
      }
      button.textContent = { ended: "Replay", paused: "Play", playing: "Pause" }[state];
      button.setAttribute("aria-label", say[state]);
      again.textContent = state === "ended" ? "Replay" : "Play";
      again.setAttribute("aria-label", state === "ended" ? say.ended : say.paused);
    }
    // The poster stays up with a Play button over it.
    function hold() {
      figure.dataset.held = "1";
      show();
    }
    function play() {
      const started = video.play();
      if (!started || typeof started.catch !== "function") return;
      started.catch(function (error) {
        if (error && error.name === "NotAllowedError") {
          refused = true;
          hold();
        } else {
          show();
        }
      });
    }
    function replay() {
      byPerson = false;
      video.currentTime = 0;
      play();
    }
    // Plays while a person can see it, pauses while they cannot.
    function sync() {
      if (byPerson || refused || video.ended) return;
      if (document.visibilityState !== "hidden" && inView) play();
      else video.pause();
    }

    button.addEventListener("click", function () {
      if (video.ended) {
        replay();
      } else if (video.paused) {
        byPerson = false;
        refused = false;
        play();
      } else {
        byPerson = true;
        video.pause();
      }
    });
    again.addEventListener("click", function () {
      if (video.ended) {
        replay();
      } else {
        byPerson = false;
        refused = false;
        play();
      }
    });
    video.addEventListener("play", show);
    video.addEventListener("pause", show);
    video.addEventListener("ended", show);
    video.addEventListener("timeupdate", function () {
      if (video.duration) line.style.width = (100 * video.currentTime) / video.duration + "%";
    });

    // Whatever the autoplay attribute began before this script ran is put
    // back to the start: the first frame is for a person who is looking.
    video.pause();
    if (video.currentTime) video.currentTime = 0;
    if (still.matches) {
      byPerson = true;
      hold();
    } else {
      show();
    }

    if ("IntersectionObserver" in window) {
      new IntersectionObserver(
        function (entries) {
          entries.forEach(function (entry) {
            inView = entry.intersectionRatio >= 0.24;
            sync();
          });
        },
        { threshold: 0.25 }
      ).observe(video);
    } else {
      sync();
    }

    return {
      figure: figure,
      sync: sync,
      // A click or a key press on the page lifts the browser's refusal.
      gesture: function (event) {
        if (!refused || figure.contains(event.target)) return;
        refused = false;
        sync();
      },
    };
  }

  // An animated logo that ran while the tab was in the background is run
  // again for the person who has now opened it.
  function replayLogos() {
    document.querySelectorAll(".locus-hero__logo img").forEach(function (img) {
      const at = img.getAttribute("src") || "";
      const mark = at.indexOf("#");
      const file = (mark < 0 ? at : at.slice(0, mark)).replace(/\?.*$/, "");
      img.setAttribute("src", file + "?seen=" + Date.now() + (mark < 0 ? "" : at.slice(mark)));
    });
  }

  function apply() {
    players = players.filter(function (player) {
      return player.figure.isConnected;
    });
    document.querySelectorAll("figure.locus-term").forEach(function (figure) {
      const player = setUp(figure);
      if (player) players.push(player);
    });
  }

  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState !== "hidden" && hiddenAtLoad) {
      hiddenAtLoad = false;
      if (!still.matches) replayLogos();
    }
    players.forEach(function (player) {
      player.sync();
    });
  });
  ["pointerdown", "pointerup", "keydown", "click"].forEach(function (type) {
    document.addEventListener(
      type,
      function (event) {
        players.forEach(function (player) {
          player.gesture(event);
        });
      },
      { passive: true }
    );
  });

  if (window.document$ && typeof window.document$.subscribe === "function") {
    window.document$.subscribe(apply);
  } else {
    document.addEventListener("DOMContentLoaded", apply);
  }
})();
