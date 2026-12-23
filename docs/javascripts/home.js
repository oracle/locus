// The home pages (stylesheets/home.css).
//
// Under the hero's code stands one run of that code: three agents, the tools
// each one called and what they returned, then the answer. This script plays
// it, once. An agent starts, its lines in the code are marked, what it did
// appears line by line, and the run passes to the next agent. After the
// answer it stands still, and the button, which read Pause, reads Play again.
//
// A press on an agent shows that agent's part whole and holds the run there.
// The Pause button holds it anywhere. Where the system asks for reduced
// motion (prefers-reduced-motion: reduce) the run stands at its end, the
// answer shown, until Play is pressed. It also waits while the window is out
// of view.
// Re-runs on Material's instant-navigation page changes.

(function () {
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");

  // How long each thing waits for the one before it, in milliseconds.
  const WAIT = {
    start: 900, // the first agent, after the run line is marked
    call: 800, // a tool call
    out: 450, // what the tool returned
    say: 700, // the first word an agent writes
    word: 45, // each word after it
    done: 1500, // an agent's part, read, before it hands over
    next: 500, // the next agent, after the point has run along the wire
  };

  // "6-7" names lines 6 and 7 of the code; "10" names line 10.
  function span(text) {
    const [first, last] = String(text || "").split("-").map(Number);
    return first ? [first, last || first] : null;
  }

  function setUp(run) {
    if (run.dataset.live) return;
    run.dataset.live = "1";

    const win = run.closest(".lh-win");
    const lines = win ? Array.from(win.querySelectorAll('pre > code > span[id^="__span"]')) : [];
    const nodes = Array.from(run.querySelectorAll(".lh-node"));
    const wires = Array.from(run.querySelectorAll(".lh-wire"));
    const steps = nodes.map((node) => document.getElementById(node.getAttribute("aria-controls")));
    if (!nodes.length || steps.some((step) => !step)) return;

    // What an agent writes appears word by word.
    steps.forEach(function (step) {
      step.querySelectorAll(".lh-run__say").forEach(function (said) {
        const words = said.textContent.trim().split(/\s+/);
        said.textContent = "";
        words.forEach(function (word, n) {
          const one = document.createElement("span");
          one.className = "lh-run__word";
          one.textContent = word;
          if (n) said.append(" ");
          said.append(one);
        });
      });
    });
    const parts = steps.map((step) =>
      Array.from(step.querySelectorAll(".lh-run__call, .lh-run__out, .lh-run__word"))
    );

    function mark(text) {
      const range = span(text);
      lines.forEach(function (line, n) {
        if (range && n + 1 >= range[0] && n + 1 <= range[1]) line.dataset.on = "1";
        else delete line.dataset.on;
      });
    }

    function appear(part, shown) {
      if (shown) {
        delete part.dataset.wait;
        part.dataset.shown = "1";
      } else {
        delete part.dataset.shown;
        part.dataset.wait = "1";
      }
    }

    // Agent k is the one shown: `state` is "run" while it works, "done" after.
    function showAgent(k, state, whole) {
      nodes.forEach(function (node, n) {
        if (n < k) node.dataset.state = "done";
        else if (n === k) node.dataset.state = state;
        else delete node.dataset.state;
        if (n === k) node.setAttribute("aria-current", "step");
        else node.removeAttribute("aria-current");
      });
      wires.forEach((wire) => delete wire.dataset.state);
      steps.forEach(function (step, n) {
        if (n === k) step.dataset.on = "1";
        else delete step.dataset.on;
      });
      parts[k].forEach((part) => appear(part, whole));
      mark(nodes[k].dataset.lines);
    }

    // The run as a list of beats: what happens, and how long after the beat before.
    const beats = [];
    const opens = [];
    function beat(wait, act) {
      beats.push({ wait: wait, act: act });
    }
    beat(0, function () {
      nodes.forEach(function (node) {
        delete node.dataset.state;
        node.removeAttribute("aria-current");
      });
      wires.forEach((wire) => delete wire.dataset.state);
      steps.forEach((step) => delete step.dataset.on);
      mark(run.dataset.startLines);
    });
    steps.forEach(function (step, k) {
      opens[k] = beats.length;
      beat(k ? WAIT.next : WAIT.start, () => showAgent(k, "run", false));
      parts[k].forEach(function (part, n) {
        const first = n === 0 || !parts[k][n - 1].classList.contains("lh-run__word");
        let wait = WAIT.out;
        if (part.classList.contains("lh-run__call")) wait = WAIT.call;
        if (part.classList.contains("lh-run__word")) wait = first ? WAIT.say : WAIT.word;
        beat(wait, () => appear(part, true));
      });
      beat(WAIT.done, function () {
        nodes[k].dataset.state = "done";
        if (wires[k]) wires[k].dataset.state = "run";
        if (k === steps.length - 1) mark(run.dataset.endLines);
      });
    });

    let at = 0; // the beat to play next
    let timer = 0;
    let paused = reduced.matches; // by the person, or by the system's setting
    let ended = false; // the run has played to its end: the next press plays it again
    let inView = false;

    function play() {
      timer = 0;
      if (!run.isConnected) return;
      beats[at].act();
      at = (at + 1) % beats.length;
      if (at === 0) {
        // One run, then it stands at the answer.
        paused = true;
        ended = true;
        label();
        return;
      }
      timer = window.setTimeout(play, beats[at].wait);
    }
    function go() {
      if (timer || paused || !inView || document.hidden) return;
      timer = window.setTimeout(play, Math.min(beats[at].wait, 400));
    }
    function hold() {
      window.clearTimeout(timer);
      timer = 0;
    }

    const button = document.createElement("button");
    button.type = "button";
    button.className = "lh-pause";
    run.querySelector(".lh-run__bar").appendChild(button);

    function label() {
      const words = ended ? "Play again" : paused ? "Play" : "Pause";
      button.textContent = words;
      button.setAttribute("aria-label", words === "Pause" ? "Pause the run" : words + ": the run");
      if (paused) run.dataset.paused = "1";
      else delete run.dataset.paused;
    }

    button.addEventListener("click", function () {
      paused = !paused;
      ended = false;
      label();
      if (paused) hold();
      else go();
    });

    // A press on an agent: its part, whole, and the run held there. Play goes
    // on with the agent after it; after the last one the run is at its end.
    nodes.forEach(function (node, k) {
      node.addEventListener("click", function () {
        const last = k === steps.length - 1;
        paused = true;
        ended = last;
        hold();
        showAgent(k, "done", true);
        at = last ? 0 : opens[k + 1];
        label();
      });
    });

    // Held from the start: the run stands at its end, the answer shown.
    if (paused) {
      showAgent(steps.length - 1, "done", true);
      mark(run.dataset.endLines);
    }
    label();

    // In a tab behind another the run would play to its end unseen.
    function shown() {
      if (!run.isConnected) {
        document.removeEventListener("visibilitychange", shown);
        return;
      }
      if (document.hidden) hold();
      else go();
    }
    document.addEventListener("visibilitychange", shown);

    if ("IntersectionObserver" in window) {
      new IntersectionObserver(
        function (entries) {
          inView = entries[entries.length - 1].isIntersecting;
          if (inView) go();
          else hold();
        },
        { threshold: 0.2 }
      ).observe(win || run);
    } else {
      inView = true;
      go();
    }
  }

  function apply() {
    document.querySelectorAll(".lh-run").forEach(setUp);
  }

  if (window.document$ && typeof window.document$.subscribe === "function") {
    window.document$.subscribe(apply);
  } else {
    document.addEventListener("DOMContentLoaded", apply);
  }
})();
