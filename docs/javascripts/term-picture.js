// Terminal recordings (figure.locus-term > picture).
//
// A recording is an animated image. It starts by itself, with nothing to
// press, and plays once: the file is made to stop on its last frame, and the
// figure says how long it is (data-seconds) and names a still of that last
// frame (data-end), so that this script knows when to offer it again and what
// to stand on. Where the system asks for reduced motion it does not start by
// itself: the picture element shows the still frame, and that needs no script.
//
// This script adds the controls. A button in the window bar reads Pause while
// the recording plays, Play while it stands on its first screen (by a press
// on Pause, or because the system asks for reduced motion) and Play again at
// its end. While the recording does not move, a button with the same words
// stands in the middle of the frame, so that a recording that stands still is
// never a picture with nothing to press. A press starts the recording from
// its first frame.
//
// The one play is a play in view. Out of view, one browser goes on with an
// animated image and another holds it, so a recording that comes back into
// view before its end is started again: its time is then the same in each.
// A browser may also play an animated image slower than it was made, so at
// the recording's end the still of its last frame takes the picture's place:
// what stands under Play again never moves.
//
// A browser may also keep an animated image where it left it: one that has
// played to its end then shows its last frame on the next page that names the
// same address, and does not move. So the address the page was written with
// is never the one shown. Every start, the first on a page included, asks for
// the recording by an address of its own, and the file is still fetched once.
// Re-runs on Material's instant-navigation page changes.

(function () {
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");

  const WORDS = { playing: "Pause", paused: "Play", ended: "Play again" };
  const SLACK = 300; // milliseconds after the recording's length before it counts as ended
  const AHEAD = 5000; // the still of the last frame is fetched this long before the end
  const UNCOVER = 400; // a picture started again is shown after this wait at the latest

  // The mark after the # of a recording's address: this page load, then the
  // number of the start, counted over every recording and every page change.
  const LOAD = Date.now().toString(36);
  let starts = 0;
  const FRESH = 300; // a picture loaded this short a time ago has not played unseen

  function setUp(figure) {
    const picture = figure.querySelector("picture");
    const bar = figure.querySelector(".locus-term__bar");
    const image = picture && picture.querySelector("img");
    const moving = picture && picture.querySelector("source[type]");
    if (!image || !moving || !bar || figure.dataset.state) return;

    // The picture's own box: the still frame and the button over the frame go in it.
    const stage = document.createElement("div");
    stage.className = "locus-term__stage";
    picture.replaceWith(stage);
    stage.append(picture);

    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "locus-term__toggle";
    bar.removeAttribute("aria-hidden");
    bar.appendChild(toggle);

    const play = document.createElement("button");
    play.type = "button";
    play.className = "locus-term__play";
    stage.append(play);

    const address = moving.getAttribute("srcset");
    const length = Number(figure.dataset.seconds) * 1000 || 0; // 0: the file plays as it is made
    // The img inside the picture names the first screen: it is what a browser
    // without the animated format shows.
    const first = image.getAttribute("src");
    const last = figure.dataset.end || ""; // none: the file itself stands on its last frame
    const stills = {}; // the first screen and the last frame, each made when first needed
    let timer = 0;
    let fetch = 0;
    let uncovering = 0;
    let loaded = window.performance.now(); // when the picture last finished loading
    let inView = !("IntersectionObserver" in window);
    let seen = false; // in view, in a tab that is shown
    let away = false; // out of view at some time since the recording started

    function state() {
      return figure.dataset.state;
    }

    // A still that can take the picture's place, not shown until it does.
    function still(address) {
      if (!stills[address]) {
        const one = new Image();
        one.className = "locus-term__screen locus-term__still locus-term__off";
        one.alt = image.alt;
        one.width = image.width;
        one.height = image.height;
        one.src = address;
        stage.insertBefore(one, play);
        stills[address] = one;
      }
      return stills[address];
    }

    // What the frame shows: the picture, or one of the stills. The others stay
    // where they are, unseen: a browser starts an animated image again only
    // while it is laid out.
    function show(screen) {
      [picture].concat(Object.values(stills)).forEach(function (one) {
        one.classList.toggle("locus-term__off", one !== screen);
      });
    }

    // The picture, started again, takes its place when it has been loaded
    // anew: until then the still stands, so that no frame of the play before
    // is seen in between.
    function uncover() {
      window.clearTimeout(uncovering);
      uncovering = 0;
      if (state() === "playing") show(picture);
    }

    function end() {
      set("ended");
      if (!last) return;
      const frame = still(last);
      if (frame.complete && frame.naturalWidth) {
        show(frame);
        return;
      }
      // Not fetched yet: until it is, the picture stands there.
      frame.addEventListener("load", function () {
        if (state() === "ended") show(frame);
      });
    }

    // The recording's one play, timed from its start.
    function time() {
      window.clearTimeout(timer);
      window.clearTimeout(fetch);
      timer = 0;
      if (!length || !seen || state() !== "playing") return;
      timer = window.setTimeout(end, length + SLACK);
      if (last) {
        fetch = window.setTimeout(function () {
          still(last);
        }, Math.max(length - AHEAD, 0));
      }
    }

    function set(next) {
      figure.dataset.state = next;
      const words = WORDS[next];
      toggle.textContent = words;
      play.textContent = next === "ended" ? words : WORDS.paused;
      const said = words === "Pause" ? "Pause the recording" : words + ": the recording";
      toggle.setAttribute("aria-label", said);
      play.setAttribute("aria-label", said);
      time();
    }

    function standStill() {
      show(still(first));
      set("paused");
    }

    function run() {
      // Where the system asks for reduced motion, the first source of the
      // picture names the still. A person who presses Play has asked for the
      // recording, so that source is taken out of the choice.
      picture.querySelectorAll("source[media]").forEach(function (source) {
        source.media = "not all";
      });
      // An animated image has no start button: given its address anew, with a
      // mark of its own after the #, it is played from its first frame, and
      // the file is not fetched a second time.
      starts += 1;
      moving.srcset = address + "#play-" + LOAD + "-" + starts;
      away = false;
      set("playing");
      window.clearTimeout(uncovering);
      uncovering = window.setTimeout(uncover, UNCOVER);
    }

    // The figure comes into view or leaves it; the tab is shown or put behind another.
    function look() {
      if (!figure.isConnected) {
        document.removeEventListener("visibilitychange", look);
        return;
      }
      const now = inView && !document.hidden;
      if (now === seen) return;
      seen = now;
      if (!length || state() !== "playing") return;
      if (!seen) {
        away = true;
        time();
        return;
      }
      const unseen = away || window.performance.now() - loaded > FRESH;
      if (image.complete && unseen) run();
      else time();
    }

    toggle.addEventListener("click", function () {
      if (state() === "playing") standStill();
      else run();
    });
    play.addEventListener("click", function () {
      run();
      toggle.focus(); // the button pressed is gone: the one in the bar takes over
    });
    image.addEventListener("load", function () {
      loaded = window.performance.now();
      if (uncovering) uncover();
      time();
    });

    if (reduced.matches) standStill();
    else run();

    document.addEventListener("visibilitychange", look);
    if (inView) {
      look();
    } else {
      new IntersectionObserver(function (entries) {
        inView = entries[entries.length - 1].isIntersecting;
        look();
      }).observe(stage);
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
