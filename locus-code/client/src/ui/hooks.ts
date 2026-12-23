// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/** The view's own hooks: what moves with time, and what follows the window. */
import { useEffect, useRef, useState } from "react";

const TICK_MS = 100;
const RESIZE_SETTLE_MS = 150;

/** A counter that advances ten times a second while `running`: the spinner and the elapsed time. */
export function useTicks(running: boolean): number {
  const [frame, setFrame] = useState(0);
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => {
      setFrame((value) => value + 1);
    }, TICK_MS);
    return () => {
      clearInterval(timer);
    };
  }, [running]);
  return frame;
}

/**
 * Calls `redraw` once a resize has settled. The terminal has already redrawn
 * what was printed at each width on the way, so a resize that ends at the
 * width it started from needs the reprint too.
 */
export function useRedrawOnResize(width: number, redraw: () => void): void {
  const seenWidth = useRef(width);
  const resized = useRef(false);
  useEffect(() => {
    if (seenWidth.current !== width) {
      seenWidth.current = width;
      resized.current = true;
    }
    if (!resized.current) return;
    const timer = setTimeout(() => {
      resized.current = false;
      redraw();
    }, RESIZE_SETTLE_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [width, redraw]);
}
