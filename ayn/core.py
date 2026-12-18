"""Word/text conversion glue used by the CLI, the IBus engine, and tests."""

import re

from .dictionary import Dictionary
from .translit import transliterate

# Matches an ASCII word token (including Arabizi digits, hyphenated compounds, snake_case, and '3/3'/'7/7' digraphs)
_TOKEN_RE = re.compile(r"'?[A-Za-z0-9]+(?:['_-][A-Za-z0-9']+)*'?")

_YAMLI_EMPHATICS = frozenset("TSDZHKQA")

_TECH_EXTS = (
    ".py", ".js", ".ts", ".tsx", ".jsx", ".md", ".json", ".yaml", ".yml",
    ".sh", ".txt", ".pdf", ".png", ".jpg", ".jpeg", ".svg", ".html", ".css",
    ".xml", ".conf", ".log", ".zip", ".tar", ".gz", ".csv", ".sql",
)

_TECH_ACRONYMS = frozenset({
    "API", "SQL", "URL", "URI", "HTTP", "HTTPS", "JSON", "YAML", "HTML", "CSS",
    "XML", "SSH", "PR", "CLI", "GUI", "CPU", "GPU", "RAM", "DNS", "VPN", "IDE",
    "OS", "UI", "UX", "AI", "ML", "LLM", "IME", "XKB", "KDE", "GTK", "PDF",
    "CSV", "SVG", "PNG", "JPG", "SDK", "DB", "CI", "CD", "AWS", "GCP", "TCP",
    "UDP", "IP", "EOF", "EOF", "UUID", "JWT", "REST", "GRPC", "ORM", "DOM",
})

_TECH_WORDS = frozenset({
    "git", "github", "gitlab", "docker", "kubernetes", "k8s", "linux", "fedora",
    "ubuntu", "debian", "python", "rust", "golang", "node", "nodejs", "npm",
    "pip", "pytest", "bash", "zsh", "sudo", "ssh", "curl", "grep", "vim",
    "neovim", "geany", "vscode", "chrome", "firefox", "slack", "zoom", "jira",
    "gmail", "email", "link", "http", "https", "localhost", "wifi", "bluetooth",
    "usb", "ibus", "json", "yaml", "html", "css", "sql", "api",
    "sdk", "cli", "pdf", "csv", "xml",
})


def is_smart_english_skip(word: str) -> bool:
    """Detect code identifiers, tech acronyms, file extensions, and common dev terms."""
    if not word or not word.isascii():
        return False
    low = word.lower()
    if low in _TECH_WORDS:
        return True
    if "_" in word:
        return True
    if any(low.endswith(ext) for ext in _TECH_EXTS):
        return True
    if word in _TECH_ACRONYMS:
        return True
    # camelCase / PascalCase code identifiers (avoid false positives on short Yamli emphatics like `maSr`)
    if len(word) >= 4 and any(c.islower() for c in word):
        internal_uppers = [c for c in word[1:] if c.isupper()]
        if internal_uppers:
            if len(word) >= 7 or any(c not in _YAMLI_EMPHATICS for c in internal_uppers):
                return True
    return False


class Converter:
    def __init__(self, dictionary: Dictionary | None = None):
        self.d = dictionary or Dictionary()

    def word(
        self,
        text: str,
        limit: int = 8,
        include_raw: bool = False,
        smart_skip: bool = True,
    ) -> list[str]:
        """Ranked candidate list for one Latin/Arabizi word.

        Priority: user manual > user learned > curated slang/seed > Trie phonetic beam search.
        When `include_raw=True`, appends the original Latin word as the last option (Yamli-style).
        """
        if not text or not text.isascii():
            return [text]
        if text.isdigit():
            return [text]
        if self.d.is_skip(text):
            return [text]

        # Manual user overrides always beat smart_english_skip
        self.d._maybe_reload()
        has_manual = text.lower() in self.d.manual
        if smart_skip and not has_manual and is_smart_english_skip(text):
            return [text]

        out: list[str] = []

        def push(items):
            for it in items:
                if it and it not in out:
                    out.append(it)

        # 1. Manual, learned, and curated slang entries
        push(self.d.candidates(text, limit=limit))

        # 2. Trie-guided probabilistic phonetic beam search (fills out ranked alternatives)
        if any(c.isalpha() or c in "2356789" for c in text):
            push(transliterate(text, limit=limit))

        if not out:
            return [text]

        if include_raw:
            out = out[: max(limit - 1, 1)]
            if text not in out:
                out.append(text)
            return out

        return out[:limit]

    def text(self, text: str, smart_skip: bool = True) -> str:
        """Convert all Latin/Arabizi words in a string while preserving punctuation, numbers, and Arabic."""
        parts = text.split(" ")
        out_parts: list[str] = []
        for part in parts:
            if not part or not part.isascii() or self.d.is_skip(part):
                out_parts.append(part)
                continue
            if smart_skip and is_smart_english_skip(part):
                out_parts.append(part)
                continue

            def _repl(m: re.Match) -> str:
                tok = m.group(0)
                if tok.isdigit():
                    return tok
                if not any(c.isalpha() or c in "2356789" for c in tok):
                    return tok
                return self.word(tok, limit=1, smart_skip=smart_skip)[0]

            out_parts.append(_TOKEN_RE.sub(_repl, part))
        return " ".join(out_parts)
