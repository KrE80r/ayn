"""System tray helper: instant D-Bus/SIGUSR1 status icon, OSD pill, and tabbed settings UI."""

from __future__ import annotations

import math
import os
import signal
import subprocess
import sys
from pathlib import Path

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("PangoCairo", "1.0")
gi.require_version("IBus", "1.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, IBus, Pango, PangoCairo

from .cli import ENGINE_ID, apply_panel_prefs, current_engine, ensure_off, toggle
from .core import Converter
from .dictionary import Dictionary
from .settings import CONFIG_DIR, ICON_STYLES, PREEDIT_STYLES, load_settings, save_settings

ICON_PX = 64
PID_PATH = CONFIG_DIR / "tray.pid"
ICONS_DIR = Path(__file__).resolve().parent / "data" / "icons"
LOGO_PNG = ICONS_DIR / "ayn-logo.png"
METAL_SILVER_PNG = ICONS_DIR / "ayn-tray.png"
METAL_EMERALD_PNG = ICONS_DIR / "ayn-tray-emerald.png"


def _hex(color: str) -> tuple[float, float, float]:
    color = color.lstrip("#")
    return tuple(int(color[i : i + 2], 16) / 255 for i in (0, 2, 4))


def _rounded_rect(cr: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def make_icon(arabic: bool, style: str, size: int = ICON_PX) -> GdkPixbuf.Pixbuf:
    """Draw a crisp tray icon (metal thorns PNGs, colored badges, or minimal glyphs)."""
    if arabic and style in ("metal", "metal_emerald"):
        png = METAL_EMERALD_PNG if style == "metal_emerald" else METAL_SILVER_PNG
        if png.exists():
            return GdkPixbuf.Pixbuf.new_from_file_at_scale(str(png), size, size, True)

    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    cr = cairo.Context(surface)
    cr.set_source_rgba(0, 0, 0, 0)
    cr.paint()

    badge_colors = {
        "emerald": ("#10b981", "#ffffff"),
        "amber": ("#f59e0b", "#1c1917"),
    }

    if arabic and style in badge_colors:
        bg_hex, fg_hex = badge_colors[style]
        pad = size * 0.04
        _rounded_rect(cr, pad, pad, size - 2 * pad, size - 2 * pad, size * 0.22)
        cr.set_source_rgb(*_hex(bg_hex))
        cr.fill()
        fg = _hex(fg_hex)
        fill_ratio = 0.72
    else:
        fg = _hex("#1c1c1c" if style == "dark" else "#f5f5f5")
        fill_ratio = 0.90

    cr.set_source_rgb(*fg)
    layout = PangoCairo.create_layout(cr)
    font = "Noto Sans Arabic Bold" if arabic else "Sans Bold"
    layout.set_font_description(Pango.FontDescription(f"{font} {size * 2}px"))
    layout.set_text("ع" if arabic else "A", -1)
    ink, _logical = layout.get_pixel_extents()
    scale = (size * fill_ratio) / max(ink.width, ink.height, 1)
    cr.scale(scale, scale)
    cr.move_to((size / scale - ink.width) / 2 - ink.x, (size / scale - ink.height) / 2 - ink.y)
    PangoCairo.show_layout(cr, layout)
    return Gdk.pixbuf_get_from_surface(surface, 0, 0, size, size)


class ModeOSD(Gtk.Window):
    """Non-focusable translucent pill shown briefly when toggling Arabic/English."""

    WIDTH = 220
    HEIGHT = 56

    def __init__(self):
        super().__init__(type=Gtk.WindowType.POPUP)
        self.set_decorated(False)
        self.set_accept_focus(False)
        self.set_focus_on_map(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_app_paintable(True)
        self.set_default_size(self.WIDTH, self.HEIGHT)
        self.set_size_request(self.WIDTH, self.HEIGHT)

        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None:
            self.set_visual(visual)

        self.arabic = False
        self._hide_id: int | None = None
        self.connect("draw", self.on_draw)

    def _reposition(self) -> None:
        display = Gdk.Display.get_default()
        if not display:
            return
        monitor = None
        seat = display.get_default_seat()
        if seat and seat.get_pointer():
            _, px, py = seat.get_pointer().get_position()
            monitor = display.get_monitor_at_point(px, py)
        if monitor is None:
            monitor = display.get_primary_monitor() or display.get_monitor(0)
        if monitor is None:
            return
        geo = monitor.get_geometry()
        x = geo.x + (geo.width - self.WIDTH) // 2
        y = geo.y + geo.height - self.HEIGHT - 96
        self.move(x, y)

    def flash(self, arabic: bool, duration_ms: int = 600) -> None:
        self.arabic = arabic
        if self._hide_id is not None:
            GLib.source_remove(self._hide_id)
            self._hide_id = None
        self._reposition()
        self.show_all()
        self.queue_draw()
        self._hide_id = GLib.timeout_add(duration_ms, self._on_timeout)

    def _on_timeout(self) -> bool:
        self._hide_id = None
        self.hide()
        return False

    def on_draw(self, _widget, cr: cairo.Context) -> bool:
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)

        w, h = self.WIDTH, self.HEIGHT
        r = h / 2.0
        _rounded_rect(cr, 1.5, 1.5, w - 3, h - 3, r)
        cr.set_source_rgba(0.09, 0.10, 0.12, 0.93)
        cr.fill_preserve()

        border = _hex("#10b981") if self.arabic else _hex("#64748b")
        cr.set_source_rgba(*border, 0.95)
        cr.set_line_width(2.0)
        cr.stroke()

        # Left emblem / badge
        bx, by, bs = 10, 8, h - 16
        if self.arabic and METAL_EMERALD_PNG.exists():
            pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(METAL_EMERALD_PNG), bs, bs, True)
            Gdk.cairo_set_source_pixbuf(cr, pb, bx + (bs - pb.get_width()) / 2, by + (bs - pb.get_height()) / 2)
            cr.paint()
        else:
            _rounded_rect(cr, bx, by, bs, bs, bs / 2)
            badge_bg = _hex("#10b981") if self.arabic else _hex("#334155")
            cr.set_source_rgb(*badge_bg)
            cr.fill()

            cr.set_source_rgb(1, 1, 1)
            g_layout = PangoCairo.create_layout(cr)
            g_font = "Noto Sans Arabic Bold 17" if self.arabic else "Sans Bold 16"
            g_layout.set_font_description(Pango.FontDescription(g_font))
            g_layout.set_text("ع" if self.arabic else "A", -1)
            g_ink, _ = g_layout.get_pixel_extents()
            cr.move_to(bx + (bs - g_ink.width) / 2 - g_ink.x, by + (bs - g_ink.height) / 2 - g_ink.y)
            PangoCairo.show_layout(cr, g_layout)

        # Label text
        cr.set_source_rgb(*_hex("#f8fafc"))
        t_layout = PangoCairo.create_layout(cr)
        t_layout.set_font_description(Pango.FontDescription("Sans Bold 12"))
        t_layout.set_text("Franco Arabic" if self.arabic else "English", -1)
        _, t_log = t_layout.get_pixel_extents()
        cr.move_to(bx + bs + 14, (h - t_log.height) / 2 - t_log.y)
        PangoCairo.show_layout(cr, t_layout)
        return False


class SettingsWindow(Gtk.Window):
    def __init__(self, tray: "Tray"):
        super().__init__(title="ayn — Settings & Live Tester")
        self.tray = tray
        self.converter = Converter()
        self.set_border_width(12)
        self.set_default_size(520, 560)
        self.set_position(Gtk.WindowPosition.CENTER)
        if LOGO_PNG.exists():
            self.set_icon_from_file(str(LOGO_PNG))
        self.connect("delete-event", self.on_close)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.add(root)

        # Header bar: metal emblem + live mode + quick toggle
        header = Gtk.Box(spacing=10)
        if LOGO_PNG.exists():
            logo_pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(LOGO_PNG), 36, 36, True)
            header.pack_start(Gtk.Image.new_from_pixbuf(logo_pb), False, False, 0)
        self.status_label = Gtk.Label()
        self.status_label.set_halign(Gtk.Align.START)
        header.pack_start(self.status_label, True, True, 0)
        toggle_btn = Gtk.Button(label="Toggle Mode")
        toggle_btn.connect("clicked", lambda *_: self.tray.on_toggle())
        header.pack_end(toggle_btn, False, False, 0)
        root.pack_start(header, False, False, 0)

        self.notebook = Gtk.Notebook()
        root.pack_start(self.notebook, True, True, 0)

        self.notebook.append_page(self._build_general_tab(), Gtk.Label(label="Live Test & Look"))
        self.notebook.append_page(self._build_dict_tab(), Gtk.Label(label="Dictionary"))
        self.notebook.append_page(self._build_cheatsheet_tab(), Gtk.Label(label="Cheat Sheet"))

        self.refresh_entries()
        self.refresh_state()
        self._update_test_preview()
        self._update_preedit_preview()

    # ── Tab 1: Live Test & Appearance ──────────────────────────────────────
    def _build_general_tab(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=10)

        # Live Franco Tester
        test_frame = Gtk.Frame(label="Live Franco Tester")
        test_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=8)
        test_frame.add(test_box)

        self.test_entry = Gtk.Entry(placeholder_text="Type Franco here, e.g. e7na 3ayzeen 2ahwa delwa2ty")
        self.test_entry.set_text("e7na 3ayzeen 2ahwa delwa2ty")
        self.test_entry.connect("changed", lambda *_: self._update_test_preview())
        test_box.pack_start(self.test_entry, False, False, 0)

        self.test_output = Gtk.Label()
        self.test_output.set_halign(Gtk.Align.END)
        self.test_output.set_selectable(True)
        test_box.pack_start(self.test_output, False, False, 0)

        cand_row = Gtk.Box(spacing=6)
        self.test_cands_label = Gtk.Label()
        self.test_cands_label.set_halign(Gtk.Align.START)
        self.test_cands_label.set_line_wrap(True)
        cand_row.pack_start(self.test_cands_label, True, True, 0)
        test_box.pack_start(cand_row, False, False, 0)
        box.pack_start(test_frame, False, False, 0)

        # Appearance & Preedit Highlight
        look_frame = Gtk.Frame(label="Visuals & Editor Highlight (fixes Geany dark theme)")
        grid = Gtk.Grid(column_spacing=10, row_spacing=8, margin=8)
        look_frame.add(grid)

        # Preedit highlight
        grid.attach(Gtk.Label(label="Typing highlight:", halign=Gtk.Align.START), 0, 0, 1, 1)
        preedit_row = Gtk.Box(spacing=6)
        self.preedit_combo = Gtk.ComboBoxText()
        cur_preedit = self.tray.settings.get("preedit_style", "teal_dark")
        for idx, (key, (label, *_)) in enumerate(PREEDIT_STYLES.items()):
            self.preedit_combo.append(key, label)
            if key == cur_preedit:
                self.preedit_combo.set_active(idx)
        self.preedit_combo.connect("changed", self.on_preedit_changed)
        preedit_row.pack_start(self.preedit_combo, True, True, 0)

        self.preedit_mode_combo = Gtk.ComboBoxText()
        self.preedit_mode_combo.append("latin", "Keep Latin (Yamli)")
        self.preedit_mode_combo.append("arabic", "Live Arabic")
        self.preedit_mode_combo.set_active_id(self.tray.settings.get("preedit_mode", "latin"))
        self.preedit_mode_combo.connect("changed", lambda c: self.tray.set_setting("preedit_mode", c.get_active_id()))
        preedit_row.pack_start(self.preedit_mode_combo, False, False, 0)
        grid.attach(preedit_row, 1, 0, 1, 1)

        self.preedit_preview = Gtk.Label()
        self.preedit_preview.set_halign(Gtk.Align.START)
        grid.attach(self.preedit_preview, 1, 1, 1, 1)

        # Tray icon style
        grid.attach(Gtk.Label(label="Tray icon:", halign=Gtk.Align.START), 0, 2, 1, 1)
        self.icon_combo = Gtk.ComboBoxText()
        cur_icon = self.tray.settings.get("icon_style", "emerald")
        for idx, (key, label) in enumerate(ICON_STYLES):
            self.icon_combo.append(key, label)
            if key == cur_icon:
                self.icon_combo.set_active(idx)
        self.icon_combo.connect("changed", self.on_icon_changed)
        grid.attach(self.icon_combo, 1, 2, 1, 1)

        # Popup theme + orientation + font size
        grid.attach(Gtk.Label(label="Candidate menu:", halign=Gtk.Align.START), 0, 3, 1, 1)
        popup_row = Gtk.Box(spacing=6)
        self.popup_theme_combo = Gtk.ComboBoxText()
        self.popup_theme_combo.append("dark", "Dark")
        self.popup_theme_combo.append("light", "Light")
        self.popup_theme_combo.set_active_id(self.tray.settings.get("popup_theme", "dark"))
        self.popup_theme_combo.connect("changed", self.on_popup_theme_changed)
        popup_row.pack_start(self.popup_theme_combo, False, False, 0)

        self.orient_combo = Gtk.ComboBoxText()
        self.orient_combo.append("vertical", "Vertical")
        self.orient_combo.append("horizontal", "Horizontal")
        self.orient_combo.set_active_id(self.tray.settings.get("popup_orientation", "vertical"))
        self.orient_combo.connect("changed", self.on_orient_changed)
        popup_row.pack_start(self.orient_combo, False, False, 0)

        popup_row.pack_start(Gtk.Label(label="Size:"), False, False, 2)
        adj = Gtk.Adjustment(value=int(self.tray.settings.get("popup_font_size", 13)), lower=10, upper=22, step_increment=1)
        self.font_spin = Gtk.SpinButton(adjustment=adj)
        self.font_spin.connect("value-changed", self.on_font_size_changed)
        popup_row.pack_start(self.font_spin, False, False, 0)
        grid.attach(popup_row, 1, 3, 1, 1)
        box.pack_start(look_frame, False, False, 0)

        # Behavior toggles
        beh_frame = Gtk.Frame(label="Behavior")
        beh_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=8)
        beh_frame.add(beh_box)

        self.osd_check = Gtk.CheckButton(label="Show floating OSD pill when toggling mode")
        self.osd_check.set_active(bool(self.tray.settings.get("show_osd", True)))
        self.osd_check.connect("toggled", lambda w: self.tray.set_setting("show_osd", w.get_active()))
        beh_box.pack_start(self.osd_check, False, False, 0)

        self.skip_check = Gtk.CheckButton(label="Auto-skip code & tech words (git, docker, camelCase, snake_case, API)")
        self.skip_check.set_active(bool(self.tray.settings.get("smart_english_skip", True)))
        self.skip_check.connect("toggled", self.on_skip_toggled)
        beh_box.pack_start(self.skip_check, False, False, 0)

        self.punct_check = Gtk.CheckButton(label="Convert punctuation to Arabic ( , → ،   ; → ؛   ? → ؟ )")
        self.punct_check.set_active(bool(self.tray.settings.get("arabic_punctuation", False)))
        self.punct_check.connect("toggled", lambda w: self.tray.set_setting("arabic_punctuation", w.get_active()))
        beh_box.pack_start(self.punct_check, False, False, 0)
        box.pack_start(beh_frame, False, False, 0)

        return box

    # ── Tab 2: Dictionary (Manual / Learned / Skip) ────────────────────────
    def _build_dict_tab(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=10)

        self.filter_entry = Gtk.Entry(placeholder_text="Filter dictionary entries...")
        self.filter_entry.connect("changed", lambda *_: self.refresh_entries())
        box.pack_start(self.filter_entry, False, False, 0)

        # Manual section
        man_frame = Gtk.Frame(label="Manual overrides (always #1)")
        man_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=6)
        man_frame.add(man_box)

        self.manual_rows = Gtk.ListBox()
        sw_m = Gtk.ScrolledWindow(min_content_height=110)
        sw_m.add(self.manual_rows)
        man_box.pack_start(sw_m, True, True, 0)

        add_row = Gtk.Box(spacing=6)
        self.latin_entry = Gtk.Entry(placeholder_text="latin (e.g. bos)")
        self.arabic_entry = Gtk.Entry(placeholder_text="arabic (e.g. بص)")
        add_row.pack_start(self.latin_entry, True, True, 0)
        add_row.pack_start(self.arabic_entry, True, True, 0)
        add_btn = Gtk.Button(label="Add")
        add_btn.connect("clicked", lambda *_: self.on_add_manual())
        add_row.pack_start(add_btn, False, False, 0)
        rm_btn = Gtk.Button(label="Remove")
        rm_btn.connect("clicked", lambda *_: self.on_remove_manual())
        add_row.pack_start(rm_btn, False, False, 0)
        man_box.pack_start(add_row, False, False, 0)
        box.pack_start(man_frame, True, True, 0)

        # Learned + Skip side by side
        bottom = Gtk.Box(spacing=8)

        learn_frame = Gtk.Frame(label="Learned picks")
        learn_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=6)
        learn_frame.add(learn_box)
        self.learned_rows = Gtk.ListBox()
        sw_l = Gtk.ScrolledWindow(min_content_height=110)
        sw_l.add(self.learned_rows)
        learn_box.pack_start(sw_l, True, True, 0)
        learn_btns = Gtk.Box(spacing=6)
        rm_l = Gtk.Button(label="Remove")
        rm_l.connect("clicked", lambda *_: self.on_remove_learned())
        clr_l = Gtk.Button(label="Clear All")
        clr_l.connect("clicked", lambda *_: self.on_clear_learned())
        learn_btns.pack_start(rm_l, True, True, 0)
        learn_btns.pack_start(clr_l, True, True, 0)
        learn_box.pack_start(learn_btns, False, False, 0)
        bottom.pack_start(learn_frame, True, True, 0)

        skip_frame = Gtk.Frame(label="Always keep English (skip)")
        skip_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=6)
        skip_frame.add(skip_box)
        self.skip_rows = Gtk.ListBox()
        sw_s = Gtk.ScrolledWindow(min_content_height=110)
        sw_s.add(self.skip_rows)
        skip_box.pack_start(sw_s, True, True, 0)
        skip_add = Gtk.Box(spacing=4)
        self.skip_entry = Gtk.Entry(placeholder_text="word...")
        skip_add.pack_start(self.skip_entry, True, True, 0)
        add_s = Gtk.Button(label="+")
        add_s.connect("clicked", lambda *_: self.on_add_skip())
        rm_s = Gtk.Button(label="−")
        rm_s.connect("clicked", lambda *_: self.on_remove_skip())
        skip_add.pack_start(add_s, False, False, 0)
        skip_add.pack_start(rm_s, False, False, 0)
        skip_box.pack_start(skip_add, False, False, 0)
        bottom.pack_start(skip_frame, True, True, 0)

        box.pack_start(bottom, True, True, 0)
        return box

    # ── Tab 3: Cheat Sheet ─────────────────────────────────────────────────
    def _build_cheatsheet_tab(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=12)
        cheat = Gtk.Label()
        cheat.set_halign(Gtk.Align.START)
        cheat.set_valign(Gtk.Align.START)
        cheat.set_line_wrap(True)
        cheat.set_markup(
            "<b>Arabizi / Franco Digits &amp; Digraphs</b>\n"
            "<tt>2</tt>  ق / ء / أ    <tt>3</tt>  ع    <tt>'3</tt> / <tt>3'</tt> / <tt>gh</tt> / <tt>8</tt>  غ    <tt>7</tt>  ح\n"
            "<tt>5</tt> / <tt>'7</tt> / <tt>7'</tt> / <tt>kh</tt>  خ    <tt>6</tt>  ط    <tt>'6</tt> / <tt>6'</tt>  ظ    <tt>9</tt>  ص    <tt>'9</tt> / <tt>9'</tt>  ض\n"
            "<tt>sh</tt> / <tt>ch</tt>  ش    <tt>th</tt>  ث/ذ    <tt>dh</tt>  ذ/ض    <tt>g</tt>  ج\n\n"
            "<b>Shortcuts While Typing</b>\n"
            "• <b>Space</b> — commit #1 Arabic candidate and insert space\n"
            "• <b>Shift + Space</b> — keep raw English word unconverted\n"
            "• <b>Alt + 1..8</b> — jump directly to candidate #1–#8\n"
            "• <b>Up / Down + Enter</b> — pick candidate (auto-learned)\n"
            "• <b>Dash (-)</b> — join prefix/words (<tt>wa-el-nas</tt> → والناس)\n"
            "• <b>Esc</b> — cancel current word\n\n"
            "<b>System Shortcuts</b>\n"
            "• Toggle Franco mode command: <tt>ayn-toggle</tt>\n"
            "• Native Arabic keyboard (eg): <tt>Meta + Alt + K</tt>\n"
            "• Left-click tray icon to toggle; right-click for menu."
        )
        box.pack_start(cheat, False, False, 0)
        return box

    # ── State & Preview Helpers ────────────────────────────────────────────
    def refresh_state(self):
        if self.tray.arabic:
            self.status_label.set_markup(
                'Mode: <span foreground="#10b981"><b>Franco Arabic (ع)</b></span>'
            )
        else:
            self.status_label.set_markup("Mode: <b>English (A)</b>")

    def _update_preedit_preview(self):
        key = self.tray.settings.get("preedit_style", "teal_dark")
        _, fg, bg, underline = PREEDIT_STYLES.get(key, PREEDIT_STYLES["teal_dark"])
        u_attr = ' underline="single"' if underline else ""
        fg_attr = f' foreground="#{fg:06x}"' if fg is not None else ""
        bg_attr = f' background="#{bg:06x}"' if bg is not None else ""
        self.preedit_preview.set_markup(
            f'<small>Preview:  </small><span{fg_attr}{bg_attr}{u_attr}> e7na </span>'
        )

    def _update_test_preview(self):
        raw = self.test_entry.get_text().strip()
        if not raw:
            self.test_output.set_markup("")
            self.test_cands_label.set_markup("")
            return
        smart = bool(self.tray.settings.get("smart_english_skip", True))
        converted = self.converter.text(raw, smart_skip=smart)
        self.test_output.set_markup(
            f'<span font_desc="Noto Sans Arabic 15"><b>{GLib.markup_escape_text(converted)}</b></span>'
        )
        last_tok = raw.split()[-1]
        cands = self.converter.word(last_tok, limit=6, smart_skip=smart)
        chips = "   ".join(f"<small>{i + 1}.</small> {GLib.markup_escape_text(c)}" for i, c in enumerate(cands))
        self.test_cands_label.set_markup(f'<span font_desc="Noto Sans Arabic 11">{chips}</span>')

    def refresh_entries(self):
        filt = self.filter_entry.get_text().strip().lower() if hasattr(self, "filter_entry") else ""
        d = Dictionary()

        for box in (self.manual_rows, self.learned_rows, self.skip_rows):
            for child in box.get_children():
                box.remove(child)

        for latin, arabics in sorted(d.manual.items()):
            for arabic in arabics:
                if filt and filt not in latin and filt not in arabic:
                    continue
                row = Gtk.ListBoxRow()
                lbl = Gtk.Label(label=f"{latin}  →  {arabic}", halign=Gtk.Align.START, margin_start=4)
                row.add(lbl)
                row.latin, row.arabic = latin, arabic
                self.manual_rows.add(row)

        for latin, counts in sorted(d.learned.items()):
            for arabic, cnt in sorted(counts.items(), key=lambda kv: -kv[1]):
                if filt and filt not in latin and filt not in arabic:
                    continue
                row = Gtk.ListBoxRow()
                lbl = Gtk.Label(label=f"{latin} → {arabic} ({cnt})", halign=Gtk.Align.START, margin_start=4)
                row.add(lbl)
                row.latin, row.arabic = latin, arabic
                self.learned_rows.add(row)

        for w in sorted(d.skip):
            if filt and filt not in w:
                continue
            row = Gtk.ListBoxRow()
            lbl = Gtk.Label(label=w, halign=Gtk.Align.START, margin_start=4)
            row.add(lbl)
            row.word = w
            self.skip_rows.add(row)

        self.manual_rows.show_all()
        self.learned_rows.show_all()
        self.skip_rows.show_all()

    # ── Signal Handlers ────────────────────────────────────────────────────
    def on_preedit_changed(self, combo):
        key = combo.get_active_id()
        if key:
            self.tray.set_setting("preedit_style", key)
            self._update_preedit_preview()

    def on_icon_changed(self, combo):
        key = combo.get_active_id()
        if key:
            self.tray.set_setting("icon_style", key)

    def on_popup_theme_changed(self, combo):
        theme = combo.get_active_id()
        if theme:
            self.tray.set_setting("popup_theme", theme)
            # Restart ibus-ui-gtk3 panel gracefully so new GTK_THEME applies immediately
            subprocess.Popen(["ibus", "restart"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def on_orient_changed(self, combo):
        val = combo.get_active_id()
        if val:
            self.tray.set_setting("popup_orientation", val)
            apply_panel_prefs(self.tray.settings)

    def on_font_size_changed(self, spin):
        self.tray.set_setting("popup_font_size", spin.get_value_as_int())
        apply_panel_prefs(self.tray.settings)

    def on_skip_toggled(self, check):
        self.tray.set_setting("smart_english_skip", check.get_active())
        self._update_test_preview()

    def on_add_manual(self):
        latin = self.latin_entry.get_text().strip()
        arabic = self.arabic_entry.get_text().strip()
        if not latin or not arabic:
            return
        Dictionary().add_manual(latin, arabic)
        self.latin_entry.set_text("")
        self.arabic_entry.set_text("")
        self.refresh_entries()
        self._update_test_preview()

    def on_remove_manual(self):
        row = self.manual_rows.get_selected_row()
        if not row:
            return
        Dictionary().remove_manual(row.latin, row.arabic)
        self.refresh_entries()
        self._update_test_preview()

    def on_remove_learned(self):
        row = self.learned_rows.get_selected_row()
        if not row:
            return
        Dictionary().remove_learned(row.latin, row.arabic)
        self.refresh_entries()

    def on_clear_learned(self):
        Dictionary().clear_learned()
        self.refresh_entries()

    def on_add_skip(self):
        w = self.skip_entry.get_text().strip()
        if not w:
            return
        Dictionary().add_skip(w)
        self.skip_entry.set_text("")
        self.refresh_entries()
        self._update_test_preview()

    def on_remove_skip(self):
        row = self.skip_rows.get_selected_row()
        if not row:
            return
        Dictionary().remove_skip(row.word)
        self.refresh_entries()
        self._update_test_preview()

    def focus_dictionary_tab(self):
        self.notebook.set_current_page(1)
        self.latin_entry.grab_focus()

    def on_close(self, *_):
        self.hide()
        return True


class Tray:
    def __init__(self):
        PID_PATH.parent.mkdir(parents=True, exist_ok=True)
        PID_PATH.write_text(str(os.getpid()), encoding="utf-8")
        self.settings = load_settings()
        ensure_off()
        self.arabic = current_engine() == ENGINE_ID
        self.window: SettingsWindow | None = None
        self.osd = ModeOSD()

        self.icon = Gtk.StatusIcon()
        self.icon.set_title("ayn")
        # Left-click toggles immediately; right-click opens context menu
        self.icon.connect("activate", lambda *_: self.on_toggle())
        self.icon.connect("popup-menu", self.on_popup_menu)
        self.update_icon()

        # Instant event-driven engine updates via IBus D-Bus signal + SIGUSR1 from ayn-toggle
        self._bus: IBus.Bus | None = None
        self._connect_ibus()
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGUSR1, self._on_sigusr1)
        # Slow fallback heartbeat only for IBus daemon restarts
        GLib.timeout_add_seconds(3, self.poll_silent)

    def _on_bus_disconnected(self, *_):
        self._bus = None
        GLib.timeout_add_seconds(2, self._reconnect_ibus)

    def _connect_ibus(self) -> None:
        try:
            bus = IBus.Bus()
            if bus.is_connected():
                bus.set_watch_ibus_signal(True)
                bus.connect("global-engine-changed", self._on_engine_changed)
                bus.connect("disconnected", self._on_bus_disconnected)
                self._bus = bus
        except Exception:
            self._bus = None

    def _reconnect_ibus(self) -> bool:
        self._connect_ibus()
        self._apply_state(current_engine() == ENGINE_ID, show_osd=False)
        return False

    def _on_engine_changed(self, _bus, engine_name: str) -> None:
        self._apply_state(engine_name == ENGINE_ID, show_osd=True)

    def _on_sigusr1(self) -> bool:
        self._apply_state(current_engine() == ENGINE_ID, show_osd=True)
        return True

    def _apply_state(self, arabic: bool, show_osd: bool = False) -> None:
        if arabic == self.arabic:
            return
        self.arabic = arabic
        self.update_icon()
        if self.window:
            self.window.refresh_state()
        if show_osd and self.settings.get("show_osd", True):
            self.osd.flash(self.arabic)

    def poll_silent(self) -> bool:
        # Reconnect bus if ibus restarted
        if self._bus is None or not self._bus.is_connected():
            self._connect_ibus()
        self._apply_state(current_engine() == ENGINE_ID, show_osd=False)
        return True

    def update_icon(self):
        style = self.settings.get("icon_style", "metal_emerald")
        self.icon.set_from_pixbuf(make_icon(self.arabic, style))
        self.icon.set_tooltip_text(
            f"ayn: {'Franco Arabic (ع)' if self.arabic else 'English (A)'}\nLeft-click to toggle · Right-click for menu"
        )

    def set_setting(self, key, value):
        if self.settings.get(key) == value:
            return
        self.settings[key] = value
        save_settings(self.settings)
        self.update_icon()

    def on_toggle(self):
        eng = toggle()
        self._apply_state(eng == ENGINE_ID, show_osd=True)

    def on_popup_menu(self, icon, button, activate_time):
        menu = Gtk.Menu()

        toggle_item = Gtk.MenuItem(
            label="Switch to English (A)" if self.arabic else "Switch to Franco Arabic (ع)"
        )
        toggle_item.connect("activate", lambda *_: self.on_toggle())
        menu.append(toggle_item)

        settings_item = Gtk.MenuItem(label="Settings & Live Tester...")
        settings_item.connect("activate", lambda *_: self.open_settings())
        menu.append(settings_item)

        add_item = Gtk.MenuItem(label="Quick Add Word...")
        add_item.connect("activate", lambda *_: self.open_settings(dict_tab=True))
        menu.append(add_item)

        menu.append(Gtk.SeparatorMenuItem())

        restart_ibus_item = Gtk.MenuItem(label="Restart IBus")
        restart_ibus_item.connect("activate", lambda *_: self.restart_ibus())
        menu.append(restart_ibus_item)

        restart_tray_item = Gtk.MenuItem(label="Restart Tray")
        restart_tray_item.connect("activate", lambda *_: self.restart_tray())
        menu.append(restart_tray_item)

        reset_item = Gtk.MenuItem(label="Reset Learned Words")
        reset_item.connect("activate", lambda *_: self._reset_learned())
        menu.append(reset_item)

        quit_item = Gtk.MenuItem(label="Quit")
        quit_item.connect("activate", lambda *_: Gtk.main_quit())
        menu.append(quit_item)

        menu.show_all()
        menu.popup(None, None, Gtk.StatusIcon.position_menu, icon, button, activate_time)

    def restart_ibus(self):
        self._bus = None
        subprocess.Popen(["ibus", "restart"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        GLib.timeout_add_seconds(1, self._reconnect_ibus)

    def restart_tray(self):
        os.execv(sys.executable, [sys.executable, "-m", "ayn.tray"])

    def _reset_learned(self):
        Dictionary().clear_learned()
        if self.window:
            self.window.refresh_entries()

    def open_settings(self, dict_tab: bool = False):
        if self.window is None:
            self.window = SettingsWindow(self)
        self.window.refresh_entries()
        self.window.refresh_state()
        self.window.show_all()
        if dict_tab:
            self.window.focus_dictionary_tab()
        self.window.present()


def main():
    Tray()
    Gtk.main()


if __name__ == "__main__":
    main()
