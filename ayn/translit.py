"""Probabilistic Trie-guided phonetic transliteration (Latin/Arabizi -> Arabic).

Replicates Yamli's core architecture fully offline:
- 250K-word Arabic frequency Trie (CAMeL Dialectal + Egyptian arzwiki + OpenSubtitles + MSA)
- Position-aware weighted phonetic beam search tailored to Egyptian & 2000s internet Franco
- Unconstrained phonetic fallback for out-of-vocabulary names/slang
- Yamli-style dash grouping (`wa-el-nas` -> `والناس`)
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import marisa_trie

LEXICON_PATH = Path(__file__).resolve().parent / "data" / "lexicon.marisa"

# Backwards-compatible tables for rule-based helpers/inspection
DIGRAPHS = {
    "sh": "ش",
    "ch": "ش",
    "th": "ث",
    "kh": "خ",
    "gh": "غ",
    "dh": "ذ",
    "zh": "ظ",
    "ph": "ف",
    "3'": "غ",
    "'3": "غ",
    "7'": "خ",
    "'7": "خ",
    "6'": "ظ",
    "'6": "ظ",
    "9'": "ض",
    "'9": "ض",
    "aa": "ا",
    "ee": "ي",
    "oo": "و",
    "ou": "و",
}

SINGLES = {
    "3": "ع",
    "2": "ء",
    "7": "ح",
    "5": "خ",
    "8": "غ",
    "9": "ص",
    "6": "ط",
    "Q": "ق",
    "K": "ك",
    "T": "ط",
    "Z": "ظ",
    "S": "ص",
    "D": "ض",
    "H": "ح",
    "a": "ا",
    "b": "ب",
    "p": "ب",
    "t": "ت",
    "j": "ج",
    "g": "ج",
    "h": "ه",
    "k": "ك",
    "l": "ل",
    "m": "م",
    "n": "ن",
    "s": "س",
    "d": "د",
    "z": "ز",
    "r": "ر",
    "w": "و",
    "o": "و",
    "u": "و",
    "e": "ي",
    "i": "ي",
    "y": "ي",
    "f": "ف",
    "v": "ف",
    "q": "ق",
    "c": "ك",
    "x": "خ",
}

VOWELS = frozenset("aeiou")
TRIPLE_RE = re.compile(r"(.)\1{2,}")

# Intentional uppercase emphatic letters (used only in mixed-case words, not Title/ALLCAPS)
UPPER_EMPHATIC: dict[str, tuple[tuple[str, float], ...]] = {
    "T": (("ط", 0.0), ("ت", 1.2)),
    "S": (("ص", 0.0), ("س", 1.2)),
    "D": (("ض", 0.0), ("د", 1.2), ("ذ", 1.3)),
    "Z": (("ظ", 0.0), ("ز", 1.2), ("ذ", 1.2)),
    "H": (("ح", 0.0), ("ه", 1.2)),
    "Q": (("ق", 0.0), ("ك", 1.4)),
    "K": (("ك", 0.0), ("ق", 1.2)),
    "A": (("ا", 0.0), ("آ", 0.2), ("أ", 0.3)),
}

# Word-initial prefixes (pos == 0)
INIT_MULTI: dict[str, tuple[tuple[str, float], ...]] = {
    "wel": (("وال", 0.08), ("ول", 0.35)),
    "wal": (("وال", 0.08), ("ول", 0.35)),
    "fel": (("فال", 0.12), ("فل", 0.35)),
    "fal": (("فال", 0.12), ("فل", 0.35)),
    "bel": (("بال", 0.08), ("بل", 0.35)),
    "bal": (("بال", 0.08), ("بل", 0.35)),
    "lel": (("لل", 0.08), ("لال", 0.55)),
    "lal": (("لل", 0.12), ("لال", 0.45)),
    "kel": (("كال", 0.10), ("كل", 0.35)),
    "kal": (("كال", 0.10), ("كل", 0.35)),
    "3al": (("عال", 0.12), ("عل", 0.15)),
    "3el": (("عال", 0.18), ("عل", 0.15)),
    "al": (("ال", 0.04), ("أل", 0.35), ("إل", 0.50)),
    "el": (("ال", 0.04), ("إل", 0.45), ("أل", 0.55)),
    "il": (("ال", 0.08), ("إل", 0.25), ("أل", 0.60)),
    "ul": (("ال", 0.20), ("أل", 0.45)),
    # Sun-letter assimilation at start of word (eddonya/edonya -> الدنيا, ennas -> الناس, eshams -> الشمس)
    "eshsh": (("الش", 0.12),),
    "esh": (("الش", 0.22), ("اش", 0.20), ("إش", 0.30)),
    "ash": (("الش", 0.28), ("اش", 0.15), ("أش", 0.18), ("عش", 0.55)),
    "edd": (("الد", 0.15), ("الض", 0.40), ("الذ", 0.50)),
    "ed": (("الد", 0.42), ("اد", 0.18), ("إد", 0.25)),
    "add": (("الد", 0.22), ("اد", 0.20), ("أد", 0.25)),
    "enn": (("الن", 0.15), ("ان", 0.22), ("إن", 0.22)),
    "ann": (("الن", 0.22), ("ان", 0.18), ("أن", 0.18)),
    "ess": (("الس", 0.15), ("الص", 0.38), ("اس", 0.22)),
    "es": (("الس", 0.42), ("الص", 0.48), ("اس", 0.16), ("إس", 0.20)),
    "ass": (("الس", 0.22), ("الص", 0.40), ("اس", 0.18), ("أس", 0.20)),
    "ett": (("الت", 0.15), ("الط", 0.38), ("ات", 0.22)),
    "et": (("الت", 0.42), ("الط", 0.48), ("ات", 0.16), ("إت", 0.22)),
    "att": (("الت", 0.22), ("الط", 0.40), ("ات", 0.18), ("أت", 0.22)),
    "err": (("الر", 0.15), ("ار", 0.25)),
    "er": (("الر", 0.42), ("ار", 0.20), ("إر", 0.25)),
    "arr": (("الر", 0.22), ("ار", 0.20), ("أر", 0.22)),
    "ezz": (("الز", 0.20), ("الذ", 0.38), ("الظ", 0.38), ("از", 0.18), ("إز", 0.22)),
    "azz": (("الز", 0.25), ("از", 0.20), ("عز", 0.55)),
    # Dropped initial alif on Egyptian definite article (lbet -> البيت, lnas -> الناس, lwa2t -> الوقت)
    "l": (("ل", 0.0), ("ال", 0.38)),
    # Initial vowel digraphs
    "aa": (("ا", 0.05), ("آ", 0.15), ("أ", 0.22), ("عا", 0.65)),
    "ee": (("اي", 0.10), ("إي", 0.15), ("ي", 0.50), ("ا", 0.45)),
    "oo": (("او", 0.12), ("أو", 0.15), ("و", 0.45), ("قو", 0.75)),
    "ou": (("او", 0.12), ("أو", 0.15), ("و", 0.45)),
    "ai": (("اي", 0.10), ("أي", 0.15), ("إي", 0.20), ("عاي", 0.65)),
    "ay": (("اي", 0.10), ("أي", 0.15), ("إي", 0.20), ("عاي", 0.65)),
    "ei": (("اي", 0.10), ("إي", 0.15), ("أي", 0.25)),
    "ey": (("اي", 0.10), ("إي", 0.15), ("أي", 0.25)),
    "aw": (("او", 0.10), ("أو", 0.10), ("عو", 0.75)),
}

# Word-initial single vowels (pos == 0)
INIT_VOWEL: dict[str, tuple[tuple[str, float], ...]] = {
    "a": (("ا", 0.05), ("أ", 0.08), ("آ", 0.35), ("ع", 0.65), ("ق", 0.85), ("إ", 0.75)),
    "e": (("ا", 0.05), ("إ", 0.08), ("أ", 0.25), ("اي", 0.40), ("إي", 0.45), ("ع", 0.80), ("ق", 0.90), ("ي", 1.10)),
    "i": (("ا", 0.08), ("إ", 0.05), ("اي", 0.35), ("إي", 0.35), ("أ", 0.35), ("ي", 0.75), ("ع", 0.95)),
    "o": (("ا", 0.12), ("أ", 0.10), ("او", 0.35), ("أو", 0.35), ("و", 0.45), ("ق", 0.75), ("ع", 0.75)),
    "u": (("ا", 0.12), ("أ", 0.10), ("او", 0.35), ("أو", 0.35), ("و", 0.45), ("ع", 0.85)),
}

# Any-position multi-char digraphs (supports BOTH Egyptian leading `'3/'7/'6/'9` and trailing `3'/7'/6'/9'`)
ANY_MULTI: dict[str, tuple[tuple[str, float], ...]] = {
    "3'": (("غ", 0.04),),
    "'3": (("غ", 0.04),),
    "7'": (("خ", 0.04),),
    "'7": (("خ", 0.04),),
    "5'": (("خ", 0.12),),
    "'5": (("خ", 0.12),),
    "6'": (("ظ", 0.04),),
    "'6": (("ظ", 0.04),),
    "9'": (("ض", 0.04),),
    "'9": (("ض", 0.04),),
    "2'": (("ء", 0.15),),
    "'2": (("ء", 0.15), ("أ", 0.18), ("ق", 0.18)),
    "sh": (("ش", 0.0), ("سه", 1.5)),
    "ch": (("ش", 0.12), ("تش", 0.45)),
    "kh": (("خ", 0.0), ("كه", 1.5)),
    "gh": (("غ", 0.0), ("جه", 1.6)),
    "th": (("ث", 0.04), ("ذ", 0.22), ("ت", 0.55), ("ظ", 0.60), ("ته", 1.4)),
    "dh": (("ذ", 0.04), ("ض", 0.22), ("ظ", 0.28), ("ده", 1.4)),
    "zh": (("ظ", 0.08), ("ذ", 0.28), ("ز", 0.55)),
    "ph": (("ف", 0.08),),
    "tch": (("تش", 0.06),),
    "dj": (("ج", 0.08),),
    "dg": (("ج", 0.08),),
    "aa": (("ا", 0.02), ("آ", 0.28), ("أ", 0.35), ("ى", 0.55), ("عا", 0.85)),
    "ee": (("ي", 0.02), ("ى", 0.45), ("اي", 0.65), ("ئ", 0.70), ("", 0.95)),
    "ie": (("ي", 0.04), ("ئ", 0.55), ("اي", 0.60)),
    "ei": (("ي", 0.04), ("اي", 0.45), ("ئ", 0.65)),
    "oo": (("و", 0.02), ("ؤ", 0.80), ("", 0.90)),
    "ou": (("و", 0.04), ("ؤ", 0.80), ("", 0.85)),
    "uu": (("و", 0.04), ("", 0.95)),
    "aw": (("و", 0.08), ("او", 0.30), ("أو", 0.45)),
    "au": (("و", 0.10), ("او", 0.35)),
    "ay": (("ي", 0.08), ("اي", 0.18), ("أي", 0.55), ("ئ", 0.65)),
    "ai": (("ي", 0.10), ("اي", 0.18), ("ائ", 0.30), ("ئ", 0.55)),
    "ey": (("ي", 0.08), ("اي", 0.30), ("", 0.85)),
    "iy": (("ي", 0.08), ("يي", 0.45)),
    "yi": (("ي", 0.10), ("يي", 0.45)),
}

# Word-final multi-char suffixes (i + len == N)
END_MULTI: dict[str, tuple[tuple[str, float], ...]] = {
    "an": (("ان", 0.04), ("ا", 0.42), ("اً", 0.48), ("ن", 0.45), ("آن", 0.70)),
    "en": (("ين", 0.10), ("ن", 0.16), ("ان", 0.55)),
    "in": (("ين", 0.08), ("ن", 0.25)),
    "on": (("ون", 0.10), ("ن", 0.22)),
    "ah": (("ة", 0.05), ("ه", 0.09), ("اح", 0.18), ("اه", 0.38), ("ا", 0.35), ("ى", 0.50)),
    "eh": (("يه", 0.12), ("ه", 0.08), ("ة", 0.10), ("ى", 0.48)),
    "oh": (("ه", 0.08), ("و", 0.12), ("وه", 0.22)),
    "ouh": (("وه", 0.15), ("ه", 0.12), ("و", 0.15)),
    "eyya": (("ية", 0.05), ("يه", 0.10)),
    "eya": (("ية", 0.06), ("يه", 0.10), ("يا", 0.14)),
    "aya": (("اية", 0.06), ("ايه", 0.10), ("ية", 0.22)),
    "ya": (("ية", 0.06), ("يه", 0.12), ("يا", 0.08), ("ى", 0.50)),
    "ia": (("ية", 0.06), ("يه", 0.12), ("يا", 0.08)),
    "aa": (("ا", 0.05), ("اء", 0.25), ("ى", 0.30), ("ة", 0.35), ("ه", 0.40)),
}

# Word-final single vowels (i == N - 1)
END_VOWEL: dict[str, tuple[tuple[str, float], ...]] = {
    "a": (("ة", 0.05), ("ا", 0.06), ("ه", 0.15), ("ى", 0.16), ("اء", 0.45), ("أ", 0.55)),
    "e": (("ي", 0.10), ("ه", 0.12), ("ة", 0.12), ("ى", 0.25), ("", 0.55)),
    "i": (("ي", 0.04), ("ى", 0.18)),
    "o": (("ه", 0.07), ("و", 0.07), ("وا", 0.20)),
    "u": (("و", 0.08), ("ه", 0.14), ("وا", 0.25)),
}

# Mid-word single vowels (0 < i < N - 1)
MID_VOWEL: dict[str, tuple[tuple[str, float], ...]] = {
    "a": (("ا", 0.08), ("", 0.14), ("أ", 0.50), ("آ", 0.65), ("ع", 0.95)),
    "e": (("", 0.10), ("ي", 0.12), ("ا", 0.50), ("ئ", 0.65), ("ع", 1.10)),
    "i": (("ي", 0.09), ("", 0.15), ("ئ", 0.60), ("إ", 0.65)),
    "o": (("", 0.10), ("و", 0.13), ("ؤ", 0.65)),
    "u": (("", 0.12), ("و", 0.13), ("ؤ", 0.65)),
}

# Consonants and Arabizi digits (any position)
CONSONANTS: dict[str, tuple[tuple[str, float], ...]] = {
    "2": (("ق", 0.08), ("ء", 0.12), ("أ", 0.14), ("ئ", 0.16), ("إ", 0.18), ("ؤ", 0.22), ("آ", 0.48)),
    "3": (("ع", 0.0), ("غ", 1.10)),
    "5": (("خ", 0.0),),
    "6": (("ط", 0.0), ("ظ", 0.65)),
    "7": (("ح", 0.0), ("خ", 1.05)),
    "8": (("غ", 0.06), ("ق", 0.45)),
    "9": (("ص", 0.04), ("ق", 0.35), ("ض", 0.65)),
    "b": (("ب", 0.0),),
    "p": (("ب", 0.08),),
    "t": (("ت", 0.0), ("ط", 0.32), ("ث", 0.52), ("ة", 0.60)),
    "j": (("ج", 0.0),),
    "g": (("ج", 0.0), ("غ", 0.60), ("ق", 0.85)),
    "h": (("ه", 0.0), ("ح", 0.20), ("ة", 0.30), ("خ", 1.35)),
    "x": (("خ", 0.28), ("كس", 0.28)),
    "d": (("د", 0.0), ("ض", 0.28), ("ذ", 0.50), ("ظ", 0.85)),
    "r": (("ر", 0.0),),
    "z": (("ز", 0.0), ("ظ", 0.30), ("ذ", 0.32), ("ض", 0.55)),
    "s": (("س", 0.0), ("ص", 0.32), ("ث", 0.52)),
    "c": (("ك", 0.22), ("س", 0.35), ("ص", 0.75), ("ش", 0.85)),
    "f": (("ف", 0.0),),
    "v": (("ف", 0.12),),
    "q": (("ق", 0.0), ("ك", 0.85)),
    "k": (("ك", 0.0), ("ق", 0.50)),
    "l": (("ل", 0.0),),
    "m": (("م", 0.0),),
    "n": (("ن", 0.0),),
    "w": (("و", 0.0), ("ؤ", 0.85)),
    "y": (("ي", 0.0), ("ى", 0.22), ("ئ", 0.70)),
}

# Known Arabic proclitics used with Yamli dash grouping (`wa-el-nas`, `kal-aghani`, `el-bet`)
DASH_PREFIXES: dict[str, tuple[str, ...]] = {
    "w": ("و",),
    "wa": ("و",),
    "we": ("و",),
    "f": ("ف",),
    "fa": ("ف",),
    "fe": ("ف",),
    "b": ("ب",),
    "ba": ("ب",),
    "be": ("ب",),
    "bi": ("ب",),
    "k": ("ك",),
    "ka": ("ك",),
    "ke": ("ك",),
    "l": ("ل",),
    "la": ("ل",),
    "le": ("ل",),
    "li": ("ل",),
    "al": ("ال",),
    "el": ("ال",),
    "il": ("ال",),
    "wal": ("وال",),
    "wel": ("وال",),
    "fal": ("فال",),
    "fel": ("فال",),
    "bal": ("بال",),
    "bel": ("بال",),
    "kal": ("كال",),
    "kel": ("كال",),
    "lal": ("لل",),
    "lel": ("لل",),
}

# Double-consonant collapse cost (for shadda like shwayya, yalla, bass, koll, geddan)
DOUBLE_COLLAPSE_BONUS = 0.06

# Silent Arabic vowel insertion between adjacent consonants (for SMS shorthand: tmm -> تمام, slm -> سلام)
SILENT_AR_VOWELS: tuple[tuple[str, float], ...] = (("ا", 1.15), ("ي", 1.35), ("و", 1.35))

# Ranking balance: final_score = FREQ_WEIGHT * log_freq - phonetic_cost
FREQ_WEIGHT = 0.28
BEAM_WIDTH = 90
OOV_BEAM_WIDTH = 16


class Lexicon:
    """Memory-mapped Arabic frequency Trie (loads in ~0.1ms)."""

    def __init__(self, path: Path = LEXICON_PATH):
        self.path = path
        self._trie: marisa_trie.RecordTrie | None = None

    def _ensure(self) -> marisa_trie.RecordTrie | None:
        if self._trie is None and self.path.exists():
            t = marisa_trie.RecordTrie("<f")
            t.mmap(str(self.path))
            self._trie = t
        return self._trie

    @property
    def available(self) -> bool:
        return self._ensure() is not None

    def has_prefix(self, prefix: str) -> bool:
        t = self._ensure()
        if t is None:
            return False
        return next(t.iterkeys(prefix), None) is not None

    def score(self, word: str) -> float | None:
        t = self._ensure()
        if t is None:
            return None
        val = t.get(word)
        return val[0][0] if val else None


_DEFAULT_LEXICON = Lexicon()


# Gentle emphatic hint when a word is Title-Cased (e.g. "Salah", "Tarek", "Habibi")
TITLE_EMPHATIC: dict[str, tuple[tuple[str, float], ...]] = {
    "T": (("ت", 0.0), ("ط", 0.08), ("ث", 0.52)),
    "S": (("س", 0.0), ("ص", 0.08), ("ث", 0.52)),
    "D": (("د", 0.0), ("ض", 0.08), ("ذ", 0.45)),
    "Z": (("ز", 0.0), ("ظ", 0.08), ("ذ", 0.30)),
    "H": (("ح", 0.05), ("ه", 0.05)),
    "Q": (("ق", 0.0), ("ك", 0.85)),
}


def _normalize_input(raw: str) -> tuple[str, str]:
    """Normalize input and return (text, case_mode): 'none' | 'title' | 'mixed'."""
    collapsed = TRIPLE_RE.sub(r"\1\1", raw)
    if len(collapsed) == 1 and collapsed in UPPER_EMPHATIC:
        return collapsed, "mixed"
    alpha = [c for c in collapsed if c.isalpha()]
    if not any(c.isupper() for c in alpha):
        return collapsed, "none"
    if all(c.isupper() for c in alpha):
        return collapsed.lower(), "none"
    if len(collapsed) > 1 and collapsed[0].isupper() and collapsed[1:].islower():
        return collapsed, "title"
    return collapsed, "mixed"


def _transitions_at(s: str, i: int, n: int, case_mode: str) -> list[tuple[int, str, float]]:
    """Return (chars_consumed, arabic_emit, cost) transitions starting at index i."""
    out: list[tuple[int, str, float]] = []
    ch_raw = s[i]
    ch = ch_raw.lower()
    low_rem = s[i:].lower()

    # 1. Word-initial multi-char prefixes (and dropped-alif `l` -> `ال`)
    if i == 0:
        for size in (5, 3, 2, 1):
            if i + size <= n:
                chunk = low_rem[:size]
                if chunk in INIT_MULTI:
                    for ar, c in INIT_MULTI[chunk]:
                        out.append((size, ar, c))

    # 2. Word-final multi-char suffixes
    for size in (4, 3, 2):
        if i + size == n:
            chunk = low_rem[:size]
            if chunk in END_MULTI:
                for ar, c in END_MULTI[chunk]:
                    out.append((size, ar, c))

    # 3. General multi-char digraphs/trigraphs (3-char, 2-char)
    if i + 3 <= n:
        chunk3 = low_rem[:3]
        if chunk3 in ANY_MULTI:
            for ar, c in ANY_MULTI[chunk3]:
                out.append((3, ar, c))
    if i + 2 <= n:
        chunk2 = low_rem[:2]
        if chunk2 in ANY_MULTI:
            for ar, c in ANY_MULTI[chunk2]:
                out.append((2, ar, c))
        # Double consonant collapse (shadda: ll -> ل, yy -> ي, ss -> س, tt -> ت, ...)
        elif chunk2[0] == chunk2[1] and chunk2[0] in CONSONANTS:
            for ar, c in CONSONANTS[chunk2[0]]:
                out.append((2, ar, c + DOUBLE_COLLAPSE_BONUS))

    # 4. Intentional uppercase emphatic single letter (or gentle Title-Case hint at pos 0)
    if case_mode == "mixed" and ch_raw in UPPER_EMPHATIC:
        for ar, c in UPPER_EMPHATIC[ch_raw]:
            out.append((1, ar, c))
        return out
    if case_mode == "title" and i == 0 and ch_raw in TITLE_EMPHATIC:
        for ar, c in TITLE_EMPHATIC[ch_raw]:
            out.append((1, ar, c))
        return out

    # 5. Single character transitions (position-aware for vowels)
    if ch in VOWELS:
        if i == 0:
            table = INIT_VOWEL[ch]
        elif i == n - 1:
            table = END_VOWEL[ch]
        else:
            table = MID_VOWEL[ch]
        for ar, c in table:
            out.append((1, ar, c))
    elif ch in CONSONANTS:
        for ar, c in CONSONANTS[ch]:
            out.append((1, ar, c))
        # Word-initial or 2-char `2` can also be bare alif (2zayak -> ازيك, 2e7na -> احنا, l2 -> لا)
        if ch == "2" and (i == 0 or n <= 2):
            out.append((1, "ا", 0.18))
        # Word-final -n after consonant can be tanwin shorthand (gdn -> جدا, shokrn -> شكرا, tb3n -> طبعا)
        if ch == "n" and i == n - 1 and i > 0 and s[i - 1].lower() not in VOWELS:
            out.append((1, "ا", 0.35))
            out.append((1, "اً", 0.50))
        # Word-final -t after consonant can be taa marbuta construct (bta3t -> بتاعة)
        if ch == "t" and i == n - 1 and i > 0:
            out.append((1, "ة", 0.35))

    return out


def _beam_decode(
    word: str,
    lexicon: Lexicon,
    limit: int = 8,
    beam_width: int = BEAM_WIDTH,
) -> list[tuple[str, float]]:
    """Run Trie-constrained phonetic beam search. Returns [(arabic_word, score), ...]."""
    s, case_mode = _normalize_input(word)
    n = len(s)
    if n == 0 or n > 24:
        return []

    prefix_cache: dict[str, bool] = {"": True}

    def ok_prefix(p: str) -> bool:
        res = prefix_cache.get(p)
        if res is None:
            res = lexicon.has_prefix(p)
            prefix_cache[p] = res
        return res

    # Allow silent Arabic vowel insertion for short/medium words when two consonants meet
    allow_bridge = n <= 10
    beams: list[dict[str, float]] = [{} for _ in range(n + 1)]
    beams[0][""] = 0.0

    for i in range(n):
        layer = beams[i]
        if not layer:
            continue
        if len(layer) > beam_width:
            items = sorted(layer.items(), key=lambda kv: kv[1])[:beam_width]
        else:
            items = list(layer.items())

        transitions = _transitions_at(s, i, n, case_mode)
        if not transitions:
            # Skip unknown symbol (e.g. stray apostrophe) with small penalty
            for prefix, cost in items:
                prev = beams[i + 1].get(prefix)
                nc = cost + 0.5
                if prev is None or nc < prev:
                    beams[i + 1][prefix] = nc
            continue

        cur_is_cons = s[i].lower() in CONSONANTS
        nxt_is_cons = (i + 1 < n) and (s[i + 1].lower() in CONSONANTS)

        for prefix, cost in items:
            for step, emit, tcost in transitions:
                nxt_prefix = prefix + emit
                if emit and not ok_prefix(nxt_prefix):
                    continue
                nc = cost + tcost
                dst = beams[i + step]
                prev = dst.get(nxt_prefix)
                if prev is None or nc < prev:
                    dst[nxt_prefix] = nc

                # SMS consonant-only shorthand bridge (e.g. tmm -> تمام, slm -> سلام, sb7 -> صباح)
                if allow_bridge and step == 1 and cur_is_cons and nxt_is_cons and emit:
                    for v_ar, v_cost in SILENT_AR_VOWELS:
                        bridged = nxt_prefix + v_ar
                        if ok_prefix(bridged):
                            bc = nc + v_cost
                            bprev = dst.get(bridged)
                            if bprev is None or bc < bprev:
                                dst[bridged] = bc

    # Score complete words in beams[n]
    scored: list[tuple[str, float]] = []
    for ar, pcost in beams[n].items():
        if not ar:
            continue
        freq = lexicon.score(ar)
        if freq is None:
            continue
        scored.append((ar, FREQ_WEIGHT * freq - pcost))

    scored.sort(key=lambda kv: -kv[1])
    return scored[:limit]


def _oov_beam(word: str, limit: int = 4) -> list[str]:
    """Unconstrained phonetic beam fallback when no lexicon word matches."""
    s, case_mode = _normalize_input(word)
    n = len(s)
    if n == 0 or n > 24:
        return []

    beams: list[dict[str, float]] = [{} for _ in range(n + 1)]
    beams[0][""] = 0.0

    for i in range(n):
        layer = beams[i]
        if not layer:
            continue
        items = sorted(layer.items(), key=lambda kv: kv[1])[:OOV_BEAM_WIDTH]
        transitions = _transitions_at(s, i, n, case_mode)
        if not transitions:
            for prefix, cost in items:
                dst = beams[i + 1]
                nc = cost + 0.5
                if prefix not in dst or nc < dst[prefix]:
                    dst[prefix] = nc
            continue
        # In OOV mode, keep only top phonetic transitions per step to avoid noisy variants
        transitions.sort(key=lambda t: t[2])
        top_trans = transitions[:4]
        for prefix, cost in items:
            for step, emit, tcost in top_trans:
                nxt = prefix + emit
                nc = cost + tcost
                dst = beams[i + step]
                prev = dst.get(nxt)
                if prev is None or nc < prev:
                    dst[nxt] = nc

    ranked = sorted(((ar, c) for ar, c in beams[n].items() if ar), key=lambda kv: kv[1])
    return [ar for ar, _ in ranked[:limit]]


@lru_cache(maxsize=4096)
def _cached_transliterate(word: str, limit: int) -> tuple[str, ...]:
    if "-" in word and not word.startswith("-") and not word.endswith("-"):
        parts = [p for p in word.split("-") if p]
        if len(parts) >= 2:
            seg_cands: list[list[str]] = []
            for idx, p in enumerate(parts):
                lp = p.lower()
                if idx < len(parts) - 1 and lp in DASH_PREFIXES:
                    seg_cands.append(list(DASH_PREFIXES[lp]))
                else:
                    seg_cands.append(transliterate(p, limit=3))
            if all(seg_cands):
                combos: list[tuple[str, float]] = [("", 0.0)]
                for sc in seg_cands:
                    nxt: list[tuple[str, float]] = []
                    for pref, rank_sum in combos:
                        for idx, cand in enumerate(sc):
                            nxt.append((pref + cand, rank_sum + idx))
                    nxt.sort(key=lambda x: x[1])
                    combos = nxt[: limit * 2]
                # Prefer joined forms attested in lexicon, then lowest rank sum
                scored = []
                for joined, rsum in combos:
                    lex_s = _DEFAULT_LEXICON.score(joined) if _DEFAULT_LEXICON.available else None
                    scored.append((joined, (lex_s or 0.0) * 0.25 - rsum))
                scored.sort(key=lambda x: -x[1])
                return tuple(dict.fromkeys(c for c, _ in scored[:limit]))

    if _DEFAULT_LEXICON.available:
        hits = _beam_decode(word, _DEFAULT_LEXICON, limit=limit)
        if hits:
            return tuple(ar for ar, _ in hits)

    return tuple(_oov_beam(word, limit=min(limit, 4)))


def transliterate(word: str, limit: int = 8, lexicon: Lexicon | None = None) -> list[str]:
    """Return ranked Arabic transliteration candidates for a Latin/Arabizi word."""
    if not word:
        return []
    if lexicon is None:
        return list(_cached_transliterate(word, limit))
    if lexicon.available:
        hits = _beam_decode(word, lexicon, limit=limit)
        if hits:
            return [ar for ar, _ in hits]
    return _oov_beam(word, limit=min(limit, 4))


def letters(word: str):
    """Yield (latin_chunk, arabic) pairs for a Latin word, longest match first."""
    i, n = 0, len(word)
    while i < n:
        for size in (2, 1):
            chunk = word[i : i + size]
            mapped = DIGRAPHS.get(chunk) or SINGLES.get(chunk)
            if mapped:
                yield chunk, mapped
                i += size
                break
        else:
            yield word[i], None
            i += 1


def rules(word: str) -> str:
    """Best single-word phonetic transliteration (uses Trie beam if available, else OOV beam)."""
    cands = transliterate(word, limit=1)
    if cands:
        return cands[0]
    return "".join(arabic for _, arabic in letters(word) if arabic)


def has_unmapped(word: str) -> bool:
    return any(arabic is None for _, arabic in letters(word))
