#!/usr/bin/env python3
"""IBus engine: captures Latin/Franco letters, shows a candidate menu, commits on space.

Features:
- Styled preedit highlight (configurable in settings.json; avoids black-on-gray in dark editors like Geany)
- Alt+1..8 instant candidate selection (zero conflict with Arabizi digits 2356789)
- Shift+Space keeps English/Latin unconverted
- Optional Arabic punctuation (، ؛ ؟)
- Smart tech/English auto-passthrough (snake_case, camelCase, acronyms, common dev terms)
- Apostrophe digraph buffering (3', 7', 6', 9') and dash grouping (wa-el-nas)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import gi

gi.require_version("IBus", "1.0")
from gi.repository import GLib, IBus

from ayn.core import Converter
from ayn.settings import PREEDIT_STYLES, SettingsStore

COMPONENT_NAME = "org.freedesktop.IBus.ayn"
ENGINE_NAME = "ayn"
ARABIZI_DIGITS = "2356789"
APOSTROPHE_DIGITS = "235679"
ARABIC_PUNCT = {",": "،", ";": "؛", "?": "؟"}

BACKSPACE = IBus.keyval_from_name("BackSpace")
ESCAPE = IBus.keyval_from_name("Escape")
RETURN = IBus.keyval_from_name("Return")
SPACE = IBus.keyval_from_name("space")
TAB = IBus.keyval_from_name("Tab")
UP = IBus.keyval_from_name("Up")
DOWN = IBus.keyval_from_name("Down")
LEFT = IBus.keyval_from_name("Left")
RIGHT = IBus.keyval_from_name("Right")


def _styled_preedit(text: str, style_key: str) -> IBus.Text:
    """Attach explicit foreground/background/underline attributes to preedit text."""
    ibus_text = IBus.Text.new_from_string(text)
    n = len(text)
    if n == 0:
        return ibus_text
    _, fg, bg, underline = PREEDIT_STYLES.get(style_key, PREEDIT_STYLES["teal_dark"])
    attrs = IBus.AttrList()
    if underline:
        attrs.append(IBus.Attribute.new(IBus.AttrType.UNDERLINE, IBus.AttrUnderline.SINGLE, 0, n))
    if fg is not None:
        attrs.append(IBus.Attribute.new(IBus.AttrType.FOREGROUND, fg, 0, n))
    if bg is not None:
        attrs.append(IBus.Attribute.new(IBus.AttrType.BACKGROUND, bg, 0, n))
    ibus_text.set_attributes(attrs)
    return ibus_text


class AynEngine(IBus.Engine):
    def __init__(self, bus, object_path):
        super().__init__(connection=bus.get_connection(), object_path=object_path)
        self.converter = Converter()
        self.settings = SettingsStore()
        self.buf = ""
        self.cands: list[str] = []
        self._default_idx = 0
        self.lut = None

    def _reset(self):
        self.buf = ""
        self.cands = []
        self._default_idx = 0
        self.lut = None
        self.update_preedit_text(IBus.Text.new_from_string(""), 0, False)
        self.hide_lookup_table()

    def _current_preedit_str(self) -> str:
        if not self.buf:
            return ""
        # Default (Yamli-style): keep the full Latin word in the editor until Space/Enter
        if self.settings.get("preedit_mode", "latin") != "arabic":
            return self.buf
        if self.cands:
            idx = self.lut.get_cursor_pos() if self.lut else self._default_idx
            if 0 <= idx < len(self.cands):
                return self.cands[idx]
            return self.cands[0]
        return self.buf

    def _update_preedit(self):
        shown = self._current_preedit_str()
        style_key = self.settings.get("preedit_style", "teal_dark")
        self.update_preedit_text(_styled_preedit(shown, style_key), len(shown), bool(shown))

    def _refresh(self):
        if not self.cands:
            self.lut = None
            self.hide_lookup_table()
            self._update_preedit()
            return
        orient = (
            IBus.Orientation.HORIZONTAL
            if self.settings.get("popup_orientation") == "horizontal"
            else IBus.Orientation.VERTICAL
        )
        lut = IBus.LookupTable.new(len(self.cands), 0, True, False)
        lut.set_orientation(orient)
        has_raw_top = len(self.cands) > 1 and self.cands[0] == self.buf
        for i, c in enumerate(self.cands):
            lut.append_candidate(IBus.Text.new_from_string(c))
            if has_raw_top:
                lbl = "·" if i == 0 else str(i)
            else:
                lbl = str(i + 1)
            lut.set_label(i, IBus.Text.new_from_string(lbl))
        lut.set_cursor_pos(self._default_idx)
        self.lut = lut
        self._update_preedit()
        self.update_lookup_table(lut, True)
        self.show_lookup_table()

    def _set_buf(self, buf: str):
        self.buf = buf
        if not buf:
            self.cands = []
            self._default_idx = 0
            self._refresh()
            return
        smart_skip = bool(self.settings.get("smart_english_skip", True))
        ar_cands = self.converter.word(buf, limit=7, include_raw=False, smart_skip=smart_skip)
        # Yamli-style dropdown: raw Latin at top (row 0), top Arabic pre-selected at row 1
        if ar_cands and ar_cands[0] != buf:
            self.cands = [buf] + [c for c in ar_cands if c != buf]
            self._default_idx = 1
        else:
            self.cands = ar_cands or [buf]
            self._default_idx = 0
        self._refresh()

    def _commit(self, raw: bool = False, index_override: int | None = None, suffix: str = ""):
        if raw:
            text = self.buf
            self._reset()
            if text or suffix:
                self.commit_text(IBus.Text.new_from_string(text + suffix))
            return
        if not self.cands:
            self._reset()
            if suffix:
                self.commit_text(IBus.Text.new_from_string(suffix))
            return
        if index_override is not None:
            index = index_override
        else:
            index = self.lut.get_cursor_pos() if self.lut else self._default_idx
        chosen = self.cands[index] if 0 <= index < len(self.cands) else self.cands[self._default_idx]
        # Only learn when the user actively picks a non-default Arabic candidate
        if index != self._default_idx and chosen != self.buf:
            self.converter.d.record(self.buf, chosen)
        # Clear preedit & popup BEFORE committing so editors always place space AFTER the word
        self._reset()
        self.commit_text(IBus.Text.new_from_string(chosen + suffix))

    def do_process_key_event(self, keyval, keycode, state):
        if state & IBus.ModifierType.RELEASE_MASK:
            return False

        # Alt+1..7 selects numbered Arabic candidate #1..#7 directly (matches visible labels)
        alt_only = (state & IBus.ModifierType.MOD1_MASK) and not (
            state & (IBus.ModifierType.CONTROL_MASK | IBus.ModifierType.SUPER_MASK | IBus.ModifierType.META_MASK)
        )
        if self.buf and alt_only and 0x31 <= keyval <= 0x38:
            num = keyval - 0x31  # 0..7
            idx = num + 1 if (len(self.cands) > 1 and self.cands[0] == self.buf) else num
            if idx < len(self.cands):
                self._commit(index_override=idx)
                return True

        if state & (
            IBus.ModifierType.CONTROL_MASK
            | IBus.ModifierType.MOD1_MASK
            | IBus.ModifierType.SUPER_MASK
            | IBus.ModifierType.META_MASK
        ):
            return False

        if self.buf:
            if keyval == BACKSPACE:
                self._set_buf(self.buf[:-1])
                return True
            if keyval == ESCAPE:
                self._reset()
                return True
            if keyval == SPACE:
                # Commit word + trailing space atomically and consume Space so editors
                # like Geany/Scintilla always place the space AFTER the committed word.
                if state & IBus.ModifierType.SHIFT_MASK:
                    self._commit(raw=True, suffix=" ")
                else:
                    self._commit(suffix=" ")
                return True
            if keyval in (RETURN, TAB):
                self._commit()
                return True
            if keyval in (UP, DOWN):
                if self.lut:
                    if keyval == UP:
                        self.lut.cursor_up()
                    else:
                        self.lut.cursor_down()
                    self._update_preedit()
                    self.update_lookup_table(self.lut, True)
                return True
            if keyval in (LEFT, RIGHT):
                self._commit()
                return False

        c = chr(keyval) if 0x20 <= keyval < 0x7F else ""
        # If the user started a word with `'` (e.g. `'hello'`), only keep it buffered
        # when the next char is an Arabizi digit (`'3`, `'7`, `'6`, `'9`, `'2`, `'5`).
        if self.buf == "'" and c and c not in APOSTROPHE_DIGITS:
            self._reset()
            self.commit_text(IBus.Text.new_from_string("'"))
            if c.isalpha() or c in ARABIZI_DIGITS:
                self._set_buf(c)
                return True
            return False

        if c and (
            c.isalpha()
            or c in ARABIZI_DIGITS
            or (c in ("-", "_") and self.buf)
            or (c == "'" and (not self.buf or self.buf[-1].isalnum()))
        ):
            self._set_buf(self.buf + c)
            return True

        # Optional Arabic punctuation (, -> ،  ; -> ؛  ? -> ؟)
        if c in ARABIC_PUNCT and self.settings.get("arabic_punctuation", False):
            punct = ARABIC_PUNCT[c]
            if self.buf:
                self._commit(suffix=punct)
            else:
                self.commit_text(IBus.Text.new_from_string(punct))
            return True

        if self.buf and c:
            # Printable punctuation/symbol: commit word + char atomically so ordering never flips
            self._commit(suffix=c)
            return True
        return False

    def do_focus_out(self):
        self._reset()
        return False

    def do_reset(self):
        self._reset()
        return False

    def do_disable(self):
        self._reset()
        return False


class AynFactory(IBus.Factory):
    def __init__(self, bus):
        super().__init__(connection=bus.get_connection(), object_path=IBus.PATH_FACTORY)
        self.bus = bus
        self.engine_id = 0

    def do_create_engine(self, engine_name):
        path = f"/org/freedesktop/IBus/ayn/engine/{self.engine_id}"
        self.engine_id += 1
        return AynEngine(self.bus, path)


def main():
    loop = GLib.MainLoop()
    bus = IBus.Bus()
    bus.connect("disconnected", lambda *_: loop.quit())
    factory = AynFactory(bus)
    bus.request_name(COMPONENT_NAME, 0)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, 15, lambda *_: loop.quit() or False)  # SIGTERM
    loop.run()


if __name__ == "__main__":
    main()
