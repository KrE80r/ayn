"""ayn CLI: toggle, convert, learn, dict, reset-learned, install."""

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
from pathlib import Path

from .settings import CONFIG_DIR, load_settings

ENGINE_ID = "ayn"
FALLBACK_ENGINE = "xkb:au::eng"
PREV_ENGINE = CONFIG_DIR / "previous_engine"
TRAY_PID = CONFIG_DIR / "tray.pid"
ARABIC_LAYOUTS = {"eg", "ara", "ar", "sy", "iq", "ma"}


def current_engine() -> str:
    try:
        out = subprocess.run(["ibus", "engine"], capture_output=True, text=True, timeout=3).stdout.strip()
    except Exception:
        return ""
    return out.splitlines()[0].strip() if out else ""


def set_engine(engine_id: str) -> bool:
    try:
        r = subprocess.run(["ibus", "engine", engine_id], capture_output=True, text=True, timeout=15)
        return r.returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        return False


def _preserve_system_layouts() -> None:
    """Tell IBus not to overwrite KDE/X11's keyboard layouts and clear conflicting Alt+Shift hotkey."""
    if shutil.which("dconf"):
        for key, val in (
            ("/desktop/ibus/general/use-system-keyboard-layout", "true"),
            ("/desktop/ibus/general/hotkey/next-engine", "@as []"),
            ("/desktop/ibus/general/hotkey/next-engine-in-menu", "@as []"),
        ):
            subprocess.run(["dconf", "write", key, val], capture_output=True)
    elif shutil.which("gsettings"):
        subprocess.run(
            ["gsettings", "set", "org.freedesktop.ibus.general", "use-system-keyboard-layout", "true"],
            capture_output=True,
        )


def apply_panel_prefs(settings: dict | None = None) -> None:
    """Apply IBus candidate popup font and orientation preferences via dconf."""
    if not shutil.which("dconf"):
        return
    cfg = settings if settings is not None else load_settings()
    font_size = int(cfg.get("popup_font_size", 13))
    orient = 0 if cfg.get("popup_orientation") == "horizontal" else 1
    font_str = f"'Noto Sans Arabic {font_size}'"
    for key, val in (
        ("/desktop/ibus/panel/use-custom-font", "true"),
        ("/desktop/ibus/panel/custom-font", font_str),
        ("/desktop/ibus/panel/lookup-table-orientation", str(orient)),
    ):
        subprocess.run(["dconf", "write", key, val], capture_output=True)


def _ensure_latin_kde_layout() -> None:
    """If KDE is currently on an Arabic layout (eg/ara), switch active group to Latin for Franco input."""
    qdbus = shutil.which("qdbus-qt6") or shutil.which("qdbus6") or shutil.which("qdbus")
    if not qdbus:
        return
    try:
        cur_r = subprocess.run(
            [qdbus, "org.kde.keyboard", "/Layouts", "getLayout"],
            capture_output=True, text=True, timeout=1,
        )
        cur_idx = int(cur_r.stdout.strip())
        if cur_idx == 0:
            return
        r = subprocess.run(
            [qdbus, "--literal", "org.kde.keyboard", "/Layouts", "getLayoutsList"],
            capture_output=True, text=True, timeout=1,
        )
        if r.returncode != 0:
            return
        codes = re.findall(r'\(sss\)\s+"([^"]+)"', r.stdout)
        if 0 <= cur_idx < len(codes) and codes[cur_idx] in ARABIC_LAYOUTS:
            for idx, code in enumerate(codes):
                if code not in ARABIC_LAYOUTS:
                    subprocess.run(
                        [qdbus, "org.kde.keyboard", "/Layouts", "setLayout", str(idx)],
                        capture_output=True, timeout=1,
                    )
                    break
    except Exception:
        return


def _notify_tray() -> None:
    """Wake running ayn.tray via SIGUSR1 for instant visual feedback."""
    try:
        if TRAY_PID.exists():
            os.kill(int(TRAY_PID.read_text(encoding="utf-8").strip()), signal.SIGUSR1)
    except (OSError, ValueError):
        pass


def toggle() -> str:
    cur = current_engine()
    if cur == ENGINE_ID:
        prev = PREV_ENGINE.read_text().strip() if PREV_ENGINE.exists() else ""
        for target in (prev, FALLBACK_ENGINE, "xkb:us::eng"):
            if target and target != ENGINE_ID and set_engine(target):
                _notify_tray()
                return target
        _notify_tray()
        return current_engine()
    PREV_ENGINE.parent.mkdir(parents=True, exist_ok=True)
    PREV_ENGINE.write_text(cur or FALLBACK_ENGINE)
    _ensure_latin_kde_layout()
    set_engine(ENGINE_ID)
    _notify_tray()
    return ENGINE_ID


def ensure_off() -> str:
    """Startup guard: never stay in transliteration mode across a login."""
    cur = current_engine()
    if cur == ENGINE_ID:
        prev = PREV_ENGINE.read_text().strip() if PREV_ENGINE.exists() else ""
        for target in (prev, FALLBACK_ENGINE, "xkb:us::eng"):
            if target and target != ENGINE_ID and set_engine(target):
                break
        cur = current_engine()
    return cur


def _install_component() -> list[Path]:
    src = (Path(__file__).parent / "component.xml").read_text(encoding="utf-8")
    xml = src.replace("@PYTHON@", sys.executable)
    tmp = Path("/tmp/ayn-component.xml")
    tmp.write_text(xml, encoding="utf-8")
    installed: list[Path] = []

    user_dest = Path.home() / ".local" / "share" / "ibus" / "component" / "ayn.xml"
    user_dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(tmp, user_dest)
    installed.append(user_dest)

    sys_dest = Path("/usr/share/ibus/component/ayn.xml")
    if sys_dest.parent.exists():
        current = sys_dest.read_text(encoding="utf-8") if sys_dest.exists() else ""
        if current != xml:
            r = subprocess.run(["sudo", "-n", "cp", str(tmp), str(sys_dest)], capture_output=True)
            if r.returncode == 0:
                installed.append(sys_dest)
            else:
                print(f"system component not updated; run: sudo cp {tmp} {sys_dest}", file=sys.stderr)
    return installed


def _install_wrapper() -> Path:
    """Install a pure-POSIX-shell toggle script (~6-10ms, zero Python startup)."""
    dest = Path.home() / ".local" / "bin" / "ayn-toggle"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(
        '#!/bin/sh\n'
        '# Instant toggle for ayn (pure shell, no Python startup overhead).\n'
        'CFG="${AYN_CONFIG:-$HOME/.config/ayn}"\n'
        'PREV_FILE="$CFG/previous_engine"\n'
        'CUR="$(ibus engine 2>/dev/null | head -n 1)"\n'
        'if [ "$CUR" = "ayn" ]; then\n'
        '    PREV=""\n'
        '    [ -r "$PREV_FILE" ] && read -r PREV < "$PREV_FILE"\n'
        '    if [ -n "$PREV" ] && [ "$PREV" != "ayn" ]; then\n'
        '        ibus engine "$PREV" >/dev/null 2>&1 || ibus engine xkb:au::eng >/dev/null 2>&1 || ibus engine xkb:us::eng >/dev/null 2>&1\n'
        '    else\n'
        '        ibus engine xkb:au::eng >/dev/null 2>&1 || ibus engine xkb:us::eng >/dev/null 2>&1\n'
        '    fi\n'
        'else\n'
        '    [ -d "$CFG" ] || mkdir -p "$CFG"\n'
        '    printf "%s\\n" "${CUR:-xkb:au::eng}" > "$PREV_FILE"\n'
        '    ibus engine ayn >/dev/null 2>&1\n'
        '    # Ensure KDE active layout is Latin (0) in the background without blocking\n'
        '    if command -v qdbus-qt6 >/dev/null 2>&1; then\n'
        '        (\n'
        '            IDX="$(qdbus-qt6 org.kde.keyboard /Layouts getLayout 2>/dev/null || true)"\n'
        '            [ -n "$IDX" ] && [ "$IDX" != "0" ] && qdbus-qt6 org.kde.keyboard /Layouts setLayout 0 >/dev/null 2>&1\n'
        '        ) &\n'
        '    fi\n'
        'fi\n'
        'if [ -r "$CFG/tray.pid" ]; then\n'
        '    read -r TPID < "$CFG/tray.pid"\n'
        '    [ -n "$TPID" ] && kill -USR1 "$TPID" 2>/dev/null || true\n'
        'fi\n',
        encoding="utf-8",
    )
    dest.chmod(0o755)
    return dest


def _install_panel() -> Path:
    """IBus panel wrapper honoring dark/light popup_theme from settings.json."""
    wrapper = Path.home() / ".local" / "bin" / "ayn-panel"
    wrapper.parent.mkdir(parents=True, exist_ok=True)
    wrapper.write_text(
        '#!/bin/sh\n'
        'CFG="${AYN_CONFIG:-$HOME/.config/ayn}/settings.json"\n'
        'if [ -r "$CFG" ] && grep -q \'"popup_theme"[[:space:]]*:[[:space:]]*"light"\' "$CFG"; then\n'
        '    export GTK_THEME=Adwaita:light\n'
        'else\n'
        '    export GTK_THEME=Adwaita:dark\n'
        'fi\n'
        'exec /usr/libexec/ibus-ui-gtk3 "$@"\n',
        encoding="utf-8",
    )
    wrapper.chmod(0o755)
    return wrapper


def _patch_ibus_conf(panel: Path) -> None:
    conf = Path("/etc/X11/xinit/xinput.d/ibus.conf")
    if not conf.exists():
        return
    content = conf.read_text(encoding="utf-8")
    desired_arg = f'XIM_ARGS="-r --xim -p {panel}"'
    if desired_arg in content:
        return
    lines = []
    for line in content.splitlines():
        if line.startswith("XIM_ARGS="):
            line = desired_arg
        lines.append(line)
    tmp = Path("/tmp/ayn-ibus.conf")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    for cmd in (
        ["sudo", "-n", "install", "-m", "644", str(tmp), str(conf)],
        ["sudo", "install", "-m", "644", str(tmp), str(conf)],
    ):
        if subprocess.run(cmd).returncode == 0:
            break


def _configure_imsettings() -> None:
    """Select IBus via imsettings and make its daemon use our themed panel."""
    panel = Path.home() / ".local" / "bin" / "ayn-panel"
    _patch_ibus_conf(panel)
    if shutil.which("imsettings-switch"):
        subprocess.run(["imsettings-switch", "ibus"], capture_output=True)


def _install_icon() -> Path | None:
    src = Path(__file__).parent / "data" / "icons" / "ayn-logo.png"
    if not src.exists():
        return None
    dest = Path.home() / ".local" / "share" / "icons" / "hicolor" / "256x256" / "apps" / "ayn.png"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(src, dest)
    return dest


def _install_autostart() -> Path:
    dest = Path.home() / ".config" / "autostart" / "ayn-tray.desktop"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=ayn tray\n"
        f"Exec={sys.executable} -m ayn.tray\n"
        "X-GNOME-Autostart-enabled=true\n",
        encoding="utf-8",
    )
    return dest


def _remove_systemd_service() -> None:
    dest = Path.home() / ".config" / "systemd" / "user" / "ayn-tray.service"
    if dest.exists():
        subprocess.run(["systemctl", "--user", "disable", "--now", "ayn-tray.service"], capture_output=True)
        dest.unlink()
        subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True)


def install() -> None:
    for path in _install_component():
        print(f"installed {path}")
    icon_path = _install_icon()
    if icon_path:
        print(f"installed {icon_path}")
    print(f"installed {_install_wrapper()}")
    print(f"installed {_install_panel()}")
    _configure_imsettings()
    _preserve_system_layouts()
    apply_panel_prefs()
    _remove_systemd_service()
    print(f"installed {_install_autostart()}")
    subprocess.run(["ibus", "restart"], capture_output=True, timeout=10)
    print("restarted ibus")


def main(argv=None):
    p = argparse.ArgumentParser(prog="ayn", description="Arabic transliteration IME helper")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("toggle", help="Switch between ayn and the previous layout")
    sub.add_parser("status", help="Print current engine")

    c = sub.add_parser("convert", help="Convert text on the command line")
    c.add_argument("text", nargs="+")

    l = sub.add_parser("learn", help="Add a manual dictionary entry")
    l.add_argument("latin")
    l.add_argument("arabic")

    sub.add_parser("dict", help="Print the user dictionary as JSON")
    sub.add_parser("reset-learned", help="Clear auto-learned entries (keeps manual entries)")
    sub.add_parser("tray", help="Launch or restart the system tray helper in the background")
    sub.add_parser("install", help="Install IBus component, toggle wrapper, panel wrapper, tray autostart")

    args = p.parse_args(argv)

    if args.cmd == "toggle":
        print(toggle())
        return 0
    if args.cmd == "status":
        print(current_engine())
        return 0
    if args.cmd == "convert":
        from .core import Converter

        print(Converter().text(" ".join(args.text)))
        return 0
    if args.cmd == "learn":
        from .dictionary import Dictionary

        Dictionary().add_manual(args.latin, args.arabic)
        print(f"learned: {args.latin} -> {args.arabic}")
        return 0
    if args.cmd == "dict":
        from .dictionary import Dictionary

        d = Dictionary()
        print(json.dumps({"manual": d.manual, "learned": d.learned, "skip": d.skip}, ensure_ascii=False, indent=1))
        return 0
    if args.cmd == "reset-learned":
        from .dictionary import Dictionary

        Dictionary().clear_learned()
        print("cleared learned entries (manual entries preserved)")
        return 0
    if args.cmd == "tray":
        try:
            if TRAY_PID.exists():
                os.kill(int(TRAY_PID.read_text(encoding="utf-8").strip()), signal.SIGTERM)
        except (OSError, ValueError):
            pass
        subprocess.Popen(
            [sys.executable, "-m", "ayn.tray"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        print("started ayn tray")
        return 0
    if args.cmd == "install":
        install()
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
