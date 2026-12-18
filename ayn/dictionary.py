"""User dictionary: manual entries, learned entries, skip list, and seed lookup."""

import json
import os
import re
from pathlib import Path

_TRIPLE_RE = re.compile(r"(.)\1{2,}")

CONFIG_DIR = Path(os.environ.get("AYN_CONFIG", Path.home() / ".config" / "ayn"))
DICT_PATH = CONFIG_DIR / "dictionary.json"
SLANG_PATH = Path(__file__).resolve().parent / "data" / "slang.json"
SEED_PATH = SLANG_PATH if SLANG_PATH.exists() else Path(__file__).resolve().parent / "data" / "seed.json"
SKIP_PATTERNS = ("@", "/", ":", ".com", ".org", ".net", ".io")


def load_seed(path: Path = SEED_PATH) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


class Dictionary:
    def __init__(self, seed: dict | None = None, dict_path: Path = DICT_PATH):
        self.seed = load_seed() if seed is None else seed
        self.path = dict_path
        self.manual: dict[str, list[str]] = {}
        self.learned: dict[str, dict[str, int]] = {}
        self.skip: list[str] = []
        self._mtime = None
        self.load()

    def load(self):
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.manual = data.get("manual", {})
            self.learned = data.get("learned", {})
            self.skip = data.get("skip", [])
            self._mtime = self.path.stat().st_mtime

    def _maybe_reload(self):
        try:
            mtime = self.path.stat().st_mtime if self.path.exists() else None
        except OSError:
            mtime = None
        if mtime != self._mtime:
            self.load()
            self._mtime = mtime

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(
                {"manual": self.manual, "learned": self.learned, "skip": self.skip},
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )

    def add_manual(self, latin: str, arabic: str):
        key = latin.lower()
        entries = self.manual.setdefault(key, [])
        if arabic not in entries:
            entries.insert(0, arabic)
        self.save()

    def remove_manual(self, latin: str, arabic: str):
        key = latin.lower()
        entries = self.manual.get(key, [])
        if arabic in entries:
            entries.remove(arabic)
            if not entries:
                self.manual.pop(key, None)
            self.save()

    def record(self, latin: str, arabic: str):
        learned = self.learned.setdefault(latin.lower(), {})
        learned[arabic] = learned.get(arabic, 0) + 1
        self.save()

    def remove_learned(self, latin: str, arabic: str):
        key = latin.lower()
        bucket = self.learned.get(key, {})
        if arabic in bucket:
            bucket.pop(arabic, None)
            if not bucket:
                self.learned.pop(key, None)
            self.save()

    def clear_learned(self):
        self.learned.clear()
        self.save()

    def add_skip(self, word: str):
        low = word.strip().lower()
        if low and low not in self.skip:
            self.skip.append(low)
            self.save()

    def remove_skip(self, word: str):
        low = word.strip().lower()
        if low in self.skip:
            self.skip.remove(low)
            self.save()

    def is_skip(self, word: str) -> bool:
        low = word.lower()
        return any(p in low for p in SKIP_PATTERNS) or low in self.skip

    def candidates(self, word: str, limit: int = 8) -> list[str]:
        self._maybe_reload()
        low = word.lower()
        out: list[str] = []

        def push(items):
            for it in items:
                if it and it not in out:
                    out.append(it)

        if low in self.manual:
            push(self.manual[low])
        learned = self.learned.get(low)
        if learned:
            push([a for a, _ in sorted(learned.items(), key=lambda kv: -kv[1])])
        if low in self.seed:
            push(self.seed[low] if isinstance(self.seed[low], list) else [self.seed[low]])
        elif _TRIPLE_RE.search(low):
            for repl in (r"\1\1", r"\1"):
                collapsed = _TRIPLE_RE.sub(repl, low)
                if collapsed in self.seed:
                    push(self.seed[collapsed] if isinstance(self.seed[collapsed], list) else [self.seed[collapsed]])
                    break
        return out[:limit]
