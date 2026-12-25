// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * What the controller is given, and what it asks of the interface.
 */

export interface PickerItem {
  id: string;
  label: string;
  detail: string;
}

export interface PickerRequest {
  title: string;
  empty: string;
  items: PickerItem[];
  /** The item to start on, if any. */
  current: string | null;
  /** A line under the list that says what choosing means: what it costs, say. */
  note?: string;
  onSelect(id: string): void;
  onCancel?(): void;
}

/** What the controller needs from the interface. */
export interface UiHooks {
  openPicker(request: PickerRequest): void;
  exit(): void;
  /** Copies text to the clipboard; false when it could not. */
  copy(text: string): boolean;
  hint(text: string): void;
  /** Clears the terminal before the transcript restarts. */
  clearScreen(): void;
}

export interface StartOptions {
  resume?: boolean | string;
  continueLast?: boolean;
  model?: string | null;
  mode?: string | null;
  prompt?: string | undefined;
  notice?: string | undefined;
}

export interface ControllerOptions {
  cwd: string;
  clientVersion: string;
  now?: () => number;
  /** Schedules a store notification; the default coalesces per event-loop turn. */
  schedule?: (flush: () => void) => void;
}

export const NO_UI: UiHooks = {
  openPicker: () => {},
  exit: () => {},
  copy: () => false,
  hint: () => {},
  clearScreen: () => {},
};
