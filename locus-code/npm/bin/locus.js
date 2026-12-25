#!/usr/bin/env node
// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The `locus` command of the npm package.
 *
 * Locus Code is a terminal interface (Node.js) on an engine (Python, on the
 * Locus SDK). Both are in one Python wheel, which this package carries. The
 * first run puts the wheel into an environment of its own under ~/.locus, and
 * every run hands over to the launcher in it, which starts the interface on
 * the Node.js that runs this file.
 *
 *   LOCUS_CODE_ENGINE   a Python that already has locus-code: nothing is set up
 *   LOCUS_CODE_PYTHON   the Python the environment is made with
 *   LOCUS_CODE_HOME     moves ~/.locus, and the engine with it
 */
import { spawn, spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import {
  accessSync,
  constants,
  existsSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  rmSync,
  statSync,
  writeFileSync,
} from "node:fs";
import { constants as osConstants, homedir } from "node:os";
import { delimiter, dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const NAME = "locus";
const MIN_NODE = 22;
const MIN_PYTHON = [3, 11];
/**
 * The module of the wheel that is the `locus` command. Python is started with
 * `-P` wherever this file starts it: it then does not look for modules in the
 * current folder. That folder is a project, and a file in it named like a
 * module must not be run in its place.
 */
const ENTRY = "locus_code.command";
/** A set-up that another process began this long ago is taken to be dead. */
const STALE_LOCK_MS = 15 * 60 * 1000;
const WAIT_STEP_MS = 500;

const WINDOWS = process.platform === "win32";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");

function say(text) {
  process.stderr.write(`${text}\n`);
}

function fail(text, code = 2) {
  say(`${NAME}: ${text}`);
  process.exit(code);
}

/**
 * The set-up cannot go on. It is thrown, not ended on the spot, so that the
 * lock is given back first: a lock left behind makes the next run wait.
 */
class SetUpError extends Error {
  constructor(message, code = 2) {
    super(message);
    this.code = code;
  }
}

/**
 * The first executable called `name` on PATH, or null. On Windows a program
 * has an ending: the ones looked for are those PATHEXT names that Node.js can
 * start as they are, which leaves out command files (.cmd, .bat).
 */
function which(name) {
  let endings = [""];
  if (WINDOWS) {
    const listed = (process.env.PATHEXT || ".COM;.EXE").toLowerCase().split(";");
    endings = [".exe", ".com"].filter((ending) => listed.includes(ending));
  }
  for (const folder of (process.env.PATH ?? "").split(delimiter)) {
    if (!folder) continue;
    for (const ending of endings) {
      const candidate = join(folder, `${name}${ending}`);
      try {
        accessSync(candidate, constants.X_OK);
        if (statSync(candidate).isFile()) return candidate;
      } catch {
        // not here
      }
    }
  }
  return null;
}

// Packages that ship built are taken first: a dependency whose newest version
// would be compiled here, and need a C or Rust toolchain for it, is then taken
// at the newest version that ships built. The plain install is the fallback.
const BUILT_ONLY = ["--only-binary", ":all:"];
const QUIET = { stdio: "ignore" };

function run(command, args, options = {}) {
  return spawnSync(command, args, { stdio: ["ignore", "inherit", "inherit"], ...options });
}

/** Whether `python` runs and is new enough for the engine. */
function pythonOk(python) {
  const check = `import sys; raise SystemExit(0 if sys.version_info >= (${MIN_PYTHON.join(", ")}) else 1)`;
  return spawnSync(python, ["-c", check], { stdio: "ignore" }).status === 0;
}

/** A Python the environment can be made with, or null. */
function findPython() {
  const named = process.env.LOCUS_CODE_PYTHON;
  if (named) {
    if (!pythonOk(named))
      throw new SetUpError(
        `LOCUS_CODE_PYTHON is ${named}, which is not a Python ${MIN_PYTHON.join(".")} or newer.`,
      );
    return named;
  }
  for (const name of ["python3.13", "python3.12", "python3.11", "python3", "python"]) {
    const found = which(name);
    if (found && pythonOk(found)) return found;
  }
  return WINDOWS ? pythonOfLauncher() : null;
}

/**
 * On Windows a Python from python.org is often not on PATH: its launcher,
 * `py`, is, and names the newest Python 3 of the machine.
 */
function pythonOfLauncher() {
  const launcher = which("py");
  if (!launcher) return null;
  const asked = spawnSync(launcher, ["-3", "-c", "import sys; print(sys.executable)"], {
    encoding: "utf8",
    stdio: ["ignore", "pipe", "ignore"],
  });
  const found = asked.status === 0 ? asked.stdout.trim() : "";
  return found && pythonOk(found) ? found : null;
}

/** The wheel this package carries. */
function findWheel() {
  const folder = join(root, "engine");
  const wheels = existsSync(folder)
    ? readdirSync(folder).filter((name) => name.endsWith(".whl"))
    : [];
  if (wheels.length !== 1)
    fail(
      `this install is incomplete: ${folder} should hold the engine's wheel and holds ` +
        `${wheels.length === 0 ? "none" : "several"}. Install the package again.`,
    );
  return join(folder, wheels[0]);
}

/** The Python of the environment in `folder`: Windows lays an environment out its own way. */
function pythonOf(folder) {
  return WINDOWS
    ? join(folder, "venv", "Scripts", "python.exe")
    : join(folder, "venv", "bin", "python");
}

/** What a finished set-up left behind: which wheel it holds. */
function installed(folder) {
  try {
    const marker = JSON.parse(readFileSync(join(folder, "installed.json"), "utf8"));
    return existsSync(pythonOf(folder)) ? marker : null;
  } catch {
    return null;
  }
}

function sleep(ms) {
  Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);
}

/**
 * One set-up at a time: a folder that exists is the lock. Returns false when
 * another process finished the set-up while this one waited.
 */
function takeLock(lock, done) {
  let told = false;
  for (;;) {
    try {
      mkdirSync(lock);
      return true;
    } catch (error) {
      if (error.code !== "EEXIST") throw error;
    }
    if (done()) return false;
    let age = Infinity;
    try {
      age = Date.now() - statSync(lock).mtimeMs;
    } catch {
      continue; // released between the two looks
    }
    if (age > STALE_LOCK_MS) {
      rmSync(lock, { recursive: true, force: true });
      continue;
    }
    if (!told) {
      say("Another locus is setting up the engine. Waiting for it.");
      told = true;
    }
    sleep(WAIT_STEP_MS);
  }
}

/** Puts the wheel and what it needs into an environment of its own in `folder`. */
function setUp(folder, wheel, stamp) {
  say(`Setting up Locus Code. This is done once and takes about a minute.`);
  say(`  The engine goes into ${folder}`);
  rmSync(folder, { recursive: true, force: true });
  mkdirSync(folder, { recursive: true });
  const venv = join(folder, "venv");
  const uv = which("uv");
  const python = findPython();
  let made = false;
  if (uv) {
    // uv brings a Python of its own when the machine has none new enough.
    const request = python ?? `>=${MIN_PYTHON.join(".")}`;
    const install = (more, options) =>
      run(uv, ["pip", "install", "--quiet", ...more, "--python", pythonOf(folder), wheel], options)
        .status === 0;
    made =
      run(uv, ["venv", "--quiet", "--python", request, venv]).status === 0 &&
      (install(BUILT_ONLY, QUIET) || install([]));
  } else if (python) {
    const pip = ["-P", "-m", "pip", "install", "--quiet", "--disable-pip-version-check"];
    const install = (more, options) =>
      run(pythonOf(folder), [...pip, ...more, wheel], options).status === 0;
    made =
      run(python, ["-P", "-m", "venv", venv]).status === 0 &&
      (install(BUILT_ONLY, QUIET) || install([]));
  } else {
    rmSync(folder, { recursive: true, force: true });
    throw new SetUpError(
      `the engine needs Python ${MIN_PYTHON.join(".")} or newer, and none was found.\n` +
        "  Install Python from https://www.python.org/downloads/ or uv from\n" +
        `  https://docs.astral.sh/uv/, then run ${NAME} again.`,
    );
  }
  if (!made) {
    rmSync(folder, { recursive: true, force: true });
    throw new SetUpError(
      "the engine could not be set up: see the messages above.\n" +
        `  Nothing was left behind. Run ${NAME} again to retry.`,
      1,
    );
  }
  writeFileSync(join(folder, "installed.json"), `${JSON.stringify(stamp)}\n`);
  say("  Done.");
}

/** Engines of other versions of this package: each is a full environment. */
function removeOthers(engines, keep) {
  let names = [];
  try {
    names = readdirSync(engines);
  } catch {
    return;
  }
  for (const name of names) {
    if (name === keep || name.endsWith(".lock")) continue;
    if (!existsSync(join(engines, name, "installed.json"))) continue;
    try {
      rmSync(join(engines, name), { recursive: true, force: true });
    } catch {
      // Windows keeps the files of a session that still runs: the next run removes it.
    }
  }
}

/** The Python that runs the engine, set up first when it is not there yet. */
function engine() {
  const own = process.env.LOCUS_CODE_ENGINE;
  if (own) return own;
  const version = JSON.parse(readFileSync(join(root, "package.json"), "utf8")).version;
  const wheel = findWheel();
  const stamp = {
    version,
    wheel: createHash("sha256").update(readFileSync(wheel)).digest("hex"),
  };
  const home = process.env.LOCUS_CODE_HOME || join(homedir(), ".locus");
  const engines = join(home, "engine");
  const folder = join(engines, version);
  const current = () => {
    const marker = installed(folder);
    return marker !== null && marker.version === stamp.version && marker.wheel === stamp.wheel;
  };
  if (current()) return pythonOf(folder);

  mkdirSync(engines, { recursive: true });
  const lock = `${folder}.lock`;
  if (takeLock(lock, current)) {
    try {
      if (!current()) setUp(folder, wheel, stamp);
      removeOthers(engines, version);
    } finally {
      rmSync(lock, { recursive: true, force: true });
    }
  }
  return pythonOf(folder);
}

function main() {
  const major = Number(process.versions.node.split(".")[0]);
  if (major < MIN_NODE)
    fail(`this is Node.js ${process.versions.node}; version ${MIN_NODE} or newer is needed.`);

  let python;
  try {
    python = engine();
  } catch (error) {
    if (error instanceof SetUpError) fail(error.message, error.code);
    throw error;
  }
  const child = spawn(python, ["-P", "-m", ENTRY, ...process.argv.slice(2)], {
    stdio: "inherit",
    env: { ...process.env, LOCUS_CODE_NODE: process.env.LOCUS_CODE_NODE || process.execPath },
  });
  // The terminal sends Ctrl+C to this process too: the session decides what
  // it means, and this one only waits for it.
  // Windows has no SIGQUIT: only the signals this machine knows are listened for.
  const known = (signal) => signal in osConstants.signals;
  for (const signal of ["SIGINT", "SIGQUIT"].filter(known)) process.on(signal, () => {});
  for (const signal of ["SIGTERM", "SIGHUP"].filter(known))
    process.on(signal, () => child.kill(signal));
  child.on("error", (error) => {
    fail(`the engine could not be started (${python}): ${error.message}`, 1);
  });
  child.on("exit", (code, signal) => {
    if (signal) {
      process.removeAllListeners(signal);
      process.kill(process.pid, signal);
      return;
    }
    process.exit(code ?? 1);
  });
}

main();
