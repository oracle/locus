// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Suspending: Ctrl+Z, or SIGTSTP from outside. The terminal goes back to the
 * shell in the state the shell expects, then the whole process group (the
 * engine and what it runs included) is stopped, as the terminal would have
 * done in line mode. SIGCONT (`fg`) takes the terminal again and redraws.
 * Windows has no job control: there the key says so and nothing is stopped.
 */
import type { ReleaseTerminal } from "./ui/App";

/**
 * After asking to be stopped, how long before the client concludes that it
 * was not: without job control the system discards the stop.
 */
const SUSPEND_FALLBACK_MS = 100;

export class Suspender {
  private release: ReleaseTerminal | null = null;
  private held: { resume(): Promise<void> } | null = null;
  private releasing = false;
  private continued = false;
  private takenBackAt = 0;
  private readonly onStopSignal = (): void => void this.suspend();

  constructor(
    private readonly isLeaving: () => boolean,
    private readonly hint: (text: string) => void,
    private readonly platform: NodeJS.Platform = process.platform,
  ) {}

  /** Listens for the signals that stop and continue the process. */
  install(): void {
    // Windows stops no process and continues none: there is nothing to listen for.
    if (this.platform === "win32") return;
    process.on("SIGTSTP", this.onStopSignal);
    process.on("SIGCONT", () => {
      this.onContinue();
    });
  }

  /** The view's way of handing the terminal back; null when the view is gone. */
  setRelease(release: ReleaseTerminal | null): void {
    this.release = release;
  }

  async suspend(): Promise<void> {
    if (this.platform === "win32") {
      // The terminal is not let go of for a stop that cannot come.
      if (!this.isLeaving()) this.hint("Cannot suspend on Windows");
      return;
    }
    if (this.isLeaving() || this.held || this.releasing || !this.release) return;
    this.releasing = true;
    try {
      this.held = await this.release();
    } catch {
      return;
    } finally {
      this.releasing = false;
    }
    this.continued = false;
    // With no listener the signal has its default action again: it stops the process.
    process.removeListener("SIGTSTP", this.onStopSignal);
    try {
      process.kill(0, "SIGTSTP");
    } catch {
      // Not stopped: the terminal is taken back below.
    }
    // Execution goes on from here once the shell continues the process. If
    // the stop was discarded (no shell with job control above the client),
    // nothing will: take the terminal back and say so. The check runs after
    // pending signals, so a real SIGCONT is seen first.
    setTimeout(() => {
      setImmediate(() => {
        const discarded = !this.continued;
        void this.takeBack().then(() => {
          if (discarded && !this.isLeaving())
            this.hint("Cannot suspend here: no shell to return to");
        });
      });
    }, SUSPEND_FALLBACK_MS);
  }

  private async takeBack(): Promise<void> {
    const handle = this.held;
    if (!handle) return;
    this.held = null;
    this.takenBackAt = Date.now();
    if (!process.listeners("SIGTSTP").includes(this.onStopSignal))
      process.on("SIGTSTP", this.onStopSignal);
    await handle.resume().catch(() => {});
  }

  private onContinue(): void {
    this.continued = true;
    if (this.isLeaving()) return;
    if (this.held) {
      void this.takeBack();
    } else if (this.release && Date.now() - this.takenBackAt > 1000) {
      // Stopped and continued by other means (SIGSTOP): the shell had the
      // terminal in between. Take it again, in raw mode, and redraw.
      void this.release()
        .then((handle) => handle.resume())
        .catch(() => {});
    }
  }
}
