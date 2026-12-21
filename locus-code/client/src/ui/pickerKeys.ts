// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The keys of the picker.
 */
import type { KeyEvent } from "../input/keys";
import { applyEditKey } from "./editKeys";
import { pickerMatches } from "./state";
import type { UiContext } from "./uiContext";

export class PickerKeys {
  constructor(private readonly ui: UiContext) {}

  key(ev: KeyEvent): void {
    const picker = this.ui.state.picker;
    if (!picker) return;
    const matches = pickerMatches(picker);
    if (ev.name === "escape") {
      this.ui.set({ picker: null });
      picker.request.onCancel?.();
      return;
    }
    if (ev.name === "enter") {
      const chosen = matches[picker.selected];
      if (!chosen) return;
      this.ui.set({ picker: null });
      picker.request.onSelect(chosen.id);
      return;
    }
    if (ev.name === "up" || ev.name === "down") {
      if (matches.length === 0) return;
      const delta = ev.name === "up" ? -1 : 1;
      this.ui.set({
        picker: {
          ...picker,
          selected: (picker.selected + delta + matches.length) % matches.length,
        },
      });
      return;
    }
    const filter = applyEditKey(picker.filter, ev);
    if (filter && filter !== picker.filter) {
      this.ui.set({
        picker: {
          ...picker,
          filter: { ...filter, text: filter.text.replace(/\n/g, " ") },
          selected: 0,
        },
      });
    }
  }
}
