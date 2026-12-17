// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The Ink view. It is thin on purpose: the state lives in the controller and
 * the interaction, the pixels come from the pure renderers. Ink keeps two
 * regions: finished blocks are printed once into the terminal's scrollback
 * (`<Static>`), everything still changing is one text node redrawn in place.
 */
import { homedir } from "node:os";
import { useEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactElement } from "react";
import { Static, Text, useCursor, usePaste, useStdout, useWindowSize } from "ink";
import type { Controller } from "../app/controller";
import { colorLevel, linesToAnsi } from "../render/ansi";
import { renderBlock } from "../render/items";
import { partition, type Block } from "../state/selectors";
import { detectBackground } from "../theme";
import type { Interaction } from "./interaction";
import { useKeys } from "./useKeys";
import { renderLive, type FrameContext } from "./views";

export interface AppProps {
  controller: Controller;
  interaction: Interaction;
  /** Fixed size, for tests; the terminal's size otherwise. */
  columns?: number;
  rows?: number;
  now?: () => number;
  home?: string;
}

const MIN_WIDTH = 20;
const TICK_MS = 100;
const RESIZE_SETTLE_MS = 150;

export function App(props: AppProps): ReactElement {
  const { controller, interaction } = props;
  const app = useSyncExternalStore(controller.subscribe, controller.getState);
  const ui = useSyncExternalStore(interaction.subscribe, interaction.getState);
  const size = useWindowSize();
  const { write } = useStdout();
  const { setCursorPosition } = useCursor();
  const width = Math.max(MIN_WIDTH, props.columns ?? size.columns);
  const rows = Math.max(12, props.rows ?? size.rows);
  const now = (props.now ?? Date.now)();

  // Animation: the spinner and the elapsed time move only while something runs.
  const animating = app.turn.running || app.phase === "starting" || ui.hint !== null;
  const [frame, setFrame] = useState(0);
  useEffect(() => {
    if (!animating) return;
    const timer = setInterval(() => setFrame((value) => value + 1), TICK_MS);
    return () => clearInterval(timer);
  }, [animating]);

  useEffect(() => {
    interaction.setWriter(write);
    return () => interaction.setWriter(null);
  }, [interaction, write]);
  interaction.setTextWidth(Math.max(10, width - 6));

  // A new width reprints the transcript, once the resize has settled.
  const printedWidth = useRef(width);
  useEffect(() => {
    if (printedWidth.current === width) return;
    const timer = setTimeout(() => {
      printedWidth.current = width;
      interaction.redraw();
    }, RESIZE_SETTLE_MS);
    return () => clearTimeout(timer);
  }, [width, interaction]);

  useKeys((event) => interaction.handleKey(event));
  usePaste((text) => interaction.handlePaste(text));

  const base = useMemo(() => {
    const level = colorLevel();
    return { color: level > 0, tint: level >= 2, background: detectBackground(), home: props.home ?? homedir() };
  }, [props.home]);
  const awaiting = useMemo(() => new Set(app.permissions.map((request) => request.toolCallId)), [app.permissions]);
  const ctx: FrameContext = { ...base, width, rows, detail: app.detail, frame, now, awaiting };

  const { fixed, live } = partition(app);
  const liveFrame = ui.closed ? { lines: [], cursor: null } : renderLive(app, ui, live, ctx);
  setCursorPosition(liveFrame.cursor ? { x: liveFrame.cursor.x, y: liveFrame.cursor.y } : undefined);

  return (
    <>
      <Static key={`${app.epoch}:${ui.redraw}`} items={fixed}>
        {(block: Block) => <Text key={block.key}>{linesToAnsi(renderBlock(block, app, { ...ctx, frame: -1 }))}</Text>}
      </Static>
      {liveFrame.lines.length > 0 ? <Text>{linesToAnsi(liveFrame.lines)}</Text> : null}
    </>
  );
}
