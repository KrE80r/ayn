<p align="center">
  <img src="assets/ayn-logo.png" alt="ayn — Arabic transliteration IME" width="180" />
</p>

<h1 align="center">ayn</h1>

<p align="center">
  <strong>Offline Yamli-style Latin/Franco-to-Arabic IBus IME for Linux — tuned for Egyptian street Arabic, 2000s internet Franco, and MSA.</strong>
</p>

---

Type Arabic the way you say it on a normal Latin keyboard, with zero internet connection and ~0.3 ms/word latency.

| You type | Output |
| :--- | :---: |
| `e7na 3ayzeen 2ahwa delwa2ty` | `احنا عايزين قهوة دلوقتي` |
| `ezayak ya sa7by 3amel eh? el7 kwayes gdn` | `ازيك يا صاحبي عامل ايه? الحمدلله كويس جدا` |
| `ba2olak eh, matkhafsh kol 7aga hatb2a tmm isa` | `بقولك ايه, متخافش كل حاجة هتبقى تمام ان شاء الله` |
| `wa-el-nas kolaha sha'3ala 3ala elmawdoo3 da` | `والناس كلها شغالة على الموضوع ده` |
| `e7na 3ayzeen git docker API delwa2ty` | `احنا عايزين git docker API دلوقتي` |

## Features

- **Yamli-style workflow:** Keeps your full Latin word in place while typing (`e7na`, `3amleen`), shows raw Latin at the top of the menu with #1 Arabic pre-selected below, and converts cleanly on `Space` / `Enter`.
- **250K-word offline frequency Trie (`1.68 MB`):** Memory-mapped `marisa_trie` (`0.1 ms` load) combined with a position-aware weighted phonetic beam search handling short-vowel elision, Egyptian `2`=`ق`/`ء`, `8`=`غ`, `g`=`ج`, sun-letter assimilation (`eddonya`→`الدنيا`, `ennas`→`الناس`), stretched chat words (`laaaaa`→`لا`, `yallaaa`→`يلا`), SMS shorthand (`mmkn`, `kwys`, `tmm`, `bgd`, `y3ny`, `gdn`), and unseen conjugated Egyptian verbs (`estannany`, `etkalemt`, `hatb2a`, `mesta3gel`).
- **Instant toggle (~13 ms):** Pure POSIX-shell `ayn-toggle` + event-driven D-Bus/SIGUSR1 tray icon + floating OSD pill (`ع Franco Arabic` / `A English`).
- **Plays nicely with KDE/X11 layouts:** Sets `use-system-keyboard-layout=true` and clears IBus's conflicting `Alt+Shift` hotkey so your native Arabic keyboard layout (e.g. `au`/`eg` via `Meta+Alt+K`) keeps working alongside Franco mode.
- **Dark-theme friendly:** Configurable preedit highlight (`Teal pill`, `Amber pill`, `Mint pill`, `Underline`), dark/light IBus candidate menu with `Noto Sans Arabic`, and a tabbed Settings & Live Tester UI.
- **Smart tech auto-skip:** Automatically keeps `git`, `docker`, `API`, `JSON`, `camelCase`, `snake_case`, and file extensions unconverted.

## Install

Requires Linux with IBus, GTK3/PyGObject (`python3-gobject`, `python3-cairo`), and Python ≥ 3.10.

```bash
./install.sh
```

This installs the package in editable mode, registers the IBus component, installs `~/.local/bin/ayn-toggle` and `~/.local/bin/ayn-panel`, configures IBus to preserve system keyboard layouts, sets up the XDG tray autostart, and restarts IBus.

### Bind a toggle shortcut (KDE Plasma)
**System Settings → Keyboard → Shortcuts → Add New → Command or Script**
- Command: `ayn-toggle`
- Suggested key: `Alt+Shift+A` or `Meta+A` (leave `Meta+Alt+K` for your native `au`/`eg` layout switcher)

## Typing Shortcuts

| Key | Action |
| :--- | :--- |
| `Space` | Commit selected Arabic candidate + space |
| `Shift + Space` | Keep raw English/Latin word unconverted + space |
| `Up` / `Down` + `Enter` / `Tab` | Choose another candidate (remembered automatically) |
| `Alt + 1..7` | Jump directly to numbered Arabic candidate #1–#7 |
| `-` | Join prefix/words without dash (`el-bet`→`البيت`, `wa-el-nas`→`والناس`) |
| `'3`/`3'`, `'7`/`7'`, `'6`/`6'`, `'9`/`9'` | Apostrophe Arabizi digraphs (`غ`, `خ`, `ظ`, `ض` — apostrophe before or after digit) |
| `Esc` | Cancel current word |

> **Geany note:** Geany defaults to a legacy floating IME box (`editor_ime_interaction=0`) that can overlap RTL spacing. Set `editor_ime_interaction` to `1` in **Edit → Preferences → Various** for clean inline preedit.

## CLI

```bash
ayn toggle                                 # switch Franco mode ON/OFF
ayn status                                 # print active IBus engine
ayn convert e7na 3ayzeen 2ahwa delwa2ty    # convert text in terminal
ayn learn bos بص                           # pin a manual override (always #1)
ayn dict                                   # print user dictionary JSON
ayn reset-learned                          # clear learned picks (keeps manual)
ayn tray                                   # launch or restart the system tray icon
```

## Dictionary & Lexicon

Candidate priority:
1. `~/.config/ayn/dictionary.json` — manual overrides, then auto-learned picks (live-reloaded)
2. `ayn/data/slang.json` — curated 2000s Franco & Egyptian chat shortcuts (`el7`, `isa`, `gdn`, `yasta`, `bos`, etc.)
3. `ayn/data/lexicon.marisa` — 250,000-word Arabic frequency Trie searched via weighted phonetic beam search
4. Unconstrained phonetic beam fallback for unseen names/slang

To rebuild the lexicon from open corpora (needs network, build-time only):

```bash
python3 scripts/build_dictionary.py
```

## Repository Layout

```text
assets/
  ayn-logo.png              # Rounded app icon (512x512)
  ayn-emblem.png            # Full-res heavy-metal ع emblem (1024x1024)
ayn/
  translit.py               # Trie-guided weighted phonetic beam search & Franco rules
  dictionary.py             # User dictionary (manual/learned/skip) + slang lookup
  core.py                   # Word/sentence conversion glue + smart tech auto-skip
  settings.py               # Shared live-reloading settings & preedit themes
  ibus_engine.py            # IBus engine (Yamli preedit, Alt+1..7, Arabic punct)
  tray.py                   # Event-driven tray icon, floating OSD pill & Settings UI
  cli.py                    # CLI & desktop installer
  component.xml             # IBus component manifest
  data/
    lexicon.marisa          # 250K-word Arabic frequency Trie
    slang.json              # Curated Egyptian/2000s Franco shortcuts
    icons/                  # Tray & window PNG icons
scripts/
  build_dictionary.py       # Offline lexicon builder
tests/
  test_translit.py          # 93-case Egyptian Franco, Trie, UX & latency test suite
```

## Tests

```bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest -v
```

## Data Credits

The offline frequency lexicon is compiled from open Arabic corpora:
- [CAMeL Lab Arabic Frequency Lists](https://github.com/CAMeL-Lab/Camel_Arabic_Frequency_Lists) (Dialectal Arabic & MSA)
- [Egyptian Arabic Wikipedia (`arzwiki`) wordlist](https://github.com/a3f/arabic-wordlists)
- [FrequencyWords / OpenSubtitles Arabic](https://github.com/hermitdave/FrequencyWords)

## License

[MIT](LICENSE)
