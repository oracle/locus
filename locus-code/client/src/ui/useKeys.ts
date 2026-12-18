// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Key input for the view. Ink reads stdin, splits it into one token per key
 * sequence and keeps pastes apart; this hook takes the raw tokens and decodes
 * them with the client's own key parser, which knows the combinations the
 * editor needs (Alt+arrows, Ctrl+J, Shift+Enter in the kitty protocol).
 */
import type { EventEmitter } from "node:events";
import { useStdin } from "ink";
import { useEffect, useEffectEvent } from "react";
import { parseKeys, type KeyEvent } from "../input/keys";

interface StdinInternals {
  setRawMode: (enabled: boolean) => void;
  isRawModeSupported: boolean;
  internal_eventEmitter?: EventEmitter;
}

export function useKeys(handler: (event: KeyEvent) => void): void {
  const stdin = useStdin() as unknown as StdinInternals;
  const { setRawMode, isRawModeSupported, internal_eventEmitter: emitter } = stdin;
  // Always the handler of the latest render, without listening again on each one.
  const onKey = useEffectEvent(handler);

  useEffect(() => {
    if (!isRawModeSupported) return;
    setRawMode(true);
    return () => {
      setRawMode(false);
    };
  }, [setRawMode, isRawModeSupported]);

  useEffect(() => {
    if (!emitter) return;
    const onInput = (data: unknown): void => {
      for (const event of parseKeys(String(data))) {
        try {
          onKey(event);
        } catch {
          // A key must never take the screen down.
        }
      }
    };
    emitter.on("input", onInput);
    return () => {
      emitter.removeListener("input", onInput);
    };
  }, [emitter]);
}
