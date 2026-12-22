// Terminal recordings (figure.locus-term > video).
//
// A recording plays once, muted, the first time a person can see it, and
// rests on its last frame. "Can see it" means the page is the tab in front
// and the recording is on screen: a page opened in a background tab waits,
// and starts from the beginning when the tab is brought forward.
//
// Around that: a Pause / Play button in the window bar that becomes Replay
// at the end, a button over the picture (Replay on the last frame, Play
// where the recording is not started for the person), and a thin line that
// shows how far the recording is.
//
// Some browsers are set to start no video by themselves. There the same
// recording plays as an animated image (the video's data-animated address):
// once, then the poster, which is the last frame. It has Stop in place of
// Pause; Play and Replay are a person's click, which a browser accepts, so
// they use the video. Where no animated image is given, the poster stays up
// with Play over it and the first click, tap or key press on the page starts
// the video.
//
// Where the system asks for reduced motion nothing starts by itself. A
// recording scrolled out of view is paused and picks up when it comes back,
// unless a person paused it or it has finished. Re-runs on Material's
// instant-navigation page changes.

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
    video.muted = true;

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

    const animated = video.dataset.animated; // the recording as an animated image
    let byPerson = false; // paused or stopped by the person, not by scrolling away
    let refused = false; // the browser would not start the video without a gesture
    let inView = !("IntersectionObserver" in window);
    let picture = null; // the animated image, while it stands in for the video
    let pictureFile = null; // its bytes, fetched once
    let pictureAsk = 0; // tells a start that was called off from the current one
    let pictureOver = false; // the animated image has played to its end
    let began = 0;
    let clock = 0;

    function state() {
      if (picture) return "playing";
      if (video.ended || pictureOver) return "ended";
      return video.paused ? "paused" : "playing";
    }
    function show() {
      const now = state();
      figure.dataset.state = now;
      if (now === "playing") delete figure.dataset.held;
      const stop = now === "playing" && picture;
      button.textContent = stop ? "Stop" : { ended: "Replay", paused: "Play", playing: "Pause" }[now];
      button.setAttribute(
        "aria-label",
        stop
          ? "Stop the recording"
          : { ended: "Play the recording again", paused: "Play the recording", playing: "Pause the recording" }[now]
      );
      again.textContent = now === "ended" ? "Replay" : "Play";
      again.setAttribute("aria-label", now === "ended" ? "Play the recording again" : "Play the recording");
      if (now === "ended") line.style.width = "100%";
    }
    // The poster stays up with a Play button over it.
    function hold() {
      figure.dataset.held = "1";
      show();
    }

    function stopPicture() {
      pictureAsk += 1;
      cancelAnimationFrame(clock);
      if (!picture) return;
      const address = picture.src;
      picture.remove();
      picture = null;
      delete figure.dataset.picture;
      URL.revokeObjectURL(address);
    }
    function followPicture() {
      if (!picture) return;
      const length = video.duration || 0;
      const at = (performance.now() - began) / 1000;
      if (length) line.style.width = Math.min(100, (100 * at) / length) + "%";
      // The recording ends on a frame that stands for some seconds. The
      // poster is that frame, so the change a second early cannot be seen.
      if (length && at >= length - 1) {
        stopPicture();
        pictureOver = true;
        show();
        return;
      }
      clock = requestAnimationFrame(followPicture);
    }
    function startPicture() {
      if (!animated || picture) return false;
      const ask = (pictureAsk += 1);
      const ready = pictureFile
        ? Promise.resolve(pictureFile)
        : fetch(animated).then(function (answer) {
            if (!answer.ok) throw new Error("no animated image");
            return answer.blob();
          });
      ready
        .then(function (file) {
          pictureFile = file;
          if (ask !== pictureAsk) return;
          const image = new Image();
          image.className = "locus-term__screen";
          image.alt = "";
          image.width = video.width;
          image.height = video.height;
          image.addEventListener("load", function () {
            if (ask !== pictureAsk) {
              URL.revokeObjectURL(image.src);
              return;
            }
            picture = image;
            figure.dataset.picture = "1";
            video.insertAdjacentElement("beforebegin", image);
            began = performance.now();
            show();
            followPicture();
          });
          image.addEventListener("error", function () {
            URL.revokeObjectURL(image.src);
            if (ask === pictureAsk) hold();
          });
          // A new address each time: an image seen before would rest on its
          // last frame and never play again.
          image.src = URL.createObjectURL(file);
        })
        .catch(function () {
          if (ask === pictureAsk) hold();
        });
      return true;
    }

    function play() {
      const started = video.play();
      if (!started || typeof started.catch !== "function") return;
      started.catch(function (error) {
        if (!error || error.name !== "NotAllowedError") {
          show();
          return;
        }
        refused = true;
        if (!startPicture()) hold();
      });
    }
    // A person's click: the browser accepts it, so the video itself plays.
    function playForPerson(fromStart) {
      stopPicture();
      byPerson = false;
      refused = false;
      pictureOver = false;
      if (fromStart) video.currentTime = 0;
      play();
    }
    // Plays while a person can see it, pauses while they cannot.
    function sync() {
      const seen = document.visibilityState !== "hidden" && inView;
      if (!seen && refused && !pictureOver && !byPerson) {
        // An animated image cannot be paused: the refusal is forgotten, and
        // the recording is tried again from the top when it is seen again.
        stopPicture();
        refused = false;
        line.style.width = "0";
        show();
        return;
      }
      if (byPerson || refused || pictureOver || video.ended) return;
      if (seen) play();
      else video.pause();
    }

    button.addEventListener("click", function () {
      const now = state();
      if (picture) {
        stopPicture();
        byPerson = true;
        line.style.width = "0";
        hold();
      } else if (now === "ended") {
        playForPerson(true);
      } else if (now === "paused") {
        playForPerson(false);
      } else {
        byPerson = true;
        video.pause();
      }
    });
    again.addEventListener("click", function () {
      playForPerson(state() === "ended");
    });
    video.addEventListener("play", function () {
      stopPicture();
      refused = false;
      pictureOver = false;
      show();
    });
    video.addEventListener("pause", show);
    video.addEventListener("ended", show);
    video.addEventListener("timeupdate", function () {
      if (video.duration && !picture) line.style.width = (100 * video.currentTime) / video.duration + "%";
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
      ).observe(figure);
    } else {
      sync();
    }

    return {
      figure: figure,
      sync: sync,
      // Where the poster is held because the browser refused, a click or a
      // key press on the page lifts the refusal.
      gesture: function (event) {
        if (!refused || picture || pictureOver || byPerson || figure.contains(event.target)) return;
        stopPicture();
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
