"""
Personal voice dictionary for Hey Claude: the words speech recognition should know for THIS user.

Built automatically (into workspace/vocab.json, private) from what's on this computer and in Hey Claude's own
data: settings' speech_words, memory files, conversation logs, skills, the Spotify library, Start-menu apps,
folder names, the git identity (name, email), and the code projects being worked on (file names, functions).
A word is worth teaching only if Whisper finds it unusual: its tokenizer needs two or more pieces for it, or it
has a shape no dictionary has (acronyms, CamelCase, digits, emails, domains, file names, snake_case).

It's used in two ways:
1. Priming. Whisper's prompt (`hotwords`, at most ~220 tokens) gets the built-in command words, the user's own
   speech_words (always first, never dropped), then the most useful automatic words for RIGHT NOW: words in the
   recent conversation, frequent ones, and in a coding context (an editor or terminal in front, or a
   conversation about code) file names and identifiers, written in code style so Whisper writes code back.
2. Correction, after recognition (correct()): known mishearings ("heard" = meant lines in memory/speech.md and
   memory/learned.md), words split apart ("tick tick" -> TickTick), spelled-out acronyms ("a s u" -> ASU),
   emails and domains said aloud ("... at gmail dot com"), near-miss spellings of unusual words, and in a
   coding context spoken code ("hey claude dot py" -> hey_claude.py, "underscore", "open paren", "snake case").

Settings always win: speech_words are pinned, speech_fixes (whole-command fixes) run first and are never
overridden, and `personal_vocab: false` turns all of this off. The dictionary is rebuilt at startup, every
few hours, and after each conversation's wrap-up review (which also records mishearings in memory/speech.md).

  python vocab.py build             rebuild workspace/vocab.json
  python vocab.py show [N]          the top N words
  python vocab.py prompt [code]     the prompt Whisper would get now (general or code context)
  python vocab.py correct "text" [code]
"""
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE / "workspace"
VOCAB_FILE = WORKSPACE / "vocab.json"
MODELS = HERE / "models"
NO_WINDOW = 0x08000000
PROMPT_TOKENS = 220            # faster-whisper keeps at most max_length // 2 - 1 = 223 tokens of hotwords
MAX_ENTRIES = 800              # everyday words; code identifiers and file names get their own MAX_CODE
MAX_CODE = 1500
REBUILD_EVERY_S = 6 * 3600

CODE_EXTS = ("py", "ps1", "psm1", "js", "mjs", "ts", "tsx", "jsx", "json", "jsonl", "md", "html", "css", "cs",
             "txt", "yml", "yaml", "toml", "ini", "cfg", "exe", "bat", "cmd", "sh", "ipynb", "cpp", "c", "h",
             "hpp", "java", "kt", "rs", "go", "rb", "php", "sql", "xml", "csv", "lock", "env")
SPOKEN_EXT = {"pie": "py", "pi": "py", "p y": "py", "python": "py", "jason": "json", "j son": "json",
              "js": "js", "j s": "js", "javascript": "js", "md": "md", "m d": "md", "markdown": "md",
              "ps1": "ps1", "ps one": "ps1", "p s one": "ps1", "p s 1": "ps1", "ps 1": "ps1",
              "html": "html", "h t m l": "html", "css": "css", "c s s": "css", "txt": "txt", "text": "txt",
              "exe": "exe", "e x e": "exe", "yaml": "yaml", "yml": "yml", "toml": "toml", "ts": "ts",
              "t s": "ts", "cs": "cs", "c s": "cs", "csv": "csv", "c s v": "csv", "sh": "sh", "bat": "bat"}
for _e in CODE_EXTS:
    SPOKEN_EXT.setdefault(_e, _e)
CODE_APPS = {"code", "code - insiders", "cursor", "windsurf", "devenv", "pycharm64", "idea64", "webstorm64",
             "rider64", "clion64", "goland64", "windowsterminal", "wt", "powershell", "pwsh", "cmd", "conhost",
             "notepad++", "sublime_text", "vim", "nvim", "gvim", "zed", "fleet", "github desktop", "githubdesktop",
             "openconsole", "mintty", "bash", "wsl", "arduino ide", "kicad", "spyder", "jupyter-lab"}
SOFT_CODE_APPS = {"claude", "chatgpt", "msedge", "chrome", "firefox"}    # code only if the talk is about code
CODE_TALK_RE = re.compile(
    r"\b(?:code|coding|function|method|variable|bug|debug|error|exception|traceback|stack trace|compile|"
    r"python|javascript|typescript|powershell|script|regex|repo|repository|git|commit|push|pull request|branch|"
    r"merge|refactor|api|json|class|module|import|library|package|syntax|indent|loop|array|dict|string|"
    r"integer|boolean|null|undefined|return|parameter|argument|terminal|command line|readme|\.py|\.js|\.ps1)\b",
    re.I)

COMMON_ACRONYMS = {"I", "A", "OK", "AM", "PM", "TV", "US", "UK", "ID", "PC", "OS", "AI", "IT", "VS", "MR", "MRS",
                   "DR", "ST", "NO", "YES", "HEY", "THE", "AND", "OR", "BUT", "FAQ", "PS", "PPS", "ETA", "FYI"}
PROTECTED = {"heyclaude", "claude"}
VERBS = {"open", "close", "start", "stop", "play", "pause", "turn", "set", "get", "show", "run", "launch", "make",
         "add", "remove", "delete", "check", "find", "search", "switch", "go", "use", "send", "read", "write"}   # the wake phrase is never rewritten
STOP = set("""a an and are as at be but by can do for from has have he her his how i if in into is it its just
me my no not of on or our she so that the their them then there these they this to too up us was we were what
when where which who why will with you your yes yeah ok okay hey claude please thanks thank""".split())

_TOKENIZER = None
_LOCK = threading.Lock()


# ================================================================== helpers
def tokenizer():
    """Whisper's own tokenizer (from any downloaded model): how many pieces a word needs = how rare it is."""
    global _TOKENIZER
    if _TOKENIZER is None:
        try:
            from tokenizers import Tokenizer
            for p in sorted(MODELS.glob("models--*/snapshots/*/tokenizer.json")):
                _TOKENIZER = Tokenizer.from_file(str(p))
                break
        except Exception:
            _TOKENIZER = None
    return _TOKENIZER


def ntok(text: str) -> int:
    tok = tokenizer()
    if tok is None:                                     # no model downloaded: a rough stand-in
        return sum(max(1, math.ceil(len(w) / 4)) for w in text.split())
    return len(tok.encode(" " + text.strip(), add_special_tokens=False).ids)


def letters(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def sound_key(s: str) -> str:
    """A rough 'sounds like' key: consonant skeleton with common English spellings folded together."""
    s = letters(s)
    for a, b in (("ph", "f"), ("ck", "k"), ("gh", ""), ("wh", "w"), ("kn", "n"), ("wr", "r"), ("th", "0"),
                 ("sh", "x"), ("ch", "x"), ("dg", "j"), ("qu", "kw"), ("x", "ks"), ("z", "s"), ("q", "k"),
                 ("ce", "se"), ("ci", "si"), ("cy", "sy"), ("c", "k"), ("v", "f"), ("dt", "t")):
        s = s.replace(a, b)
    if not s:
        return ""
    head, rest = s[0], re.sub(r"[aeiouyw]", "", s[1:])
    out = head
    for ch in rest:
        if ch != out[-1]:
            out += ch
    return out


def similar(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


def is_unusual(term: str) -> bool:
    """Would Whisper likely get this wrong on its own?"""
    t = term.strip()
    if not t or len(t) > 48:
        return False
    if re.search(r"[@_/\\]|\.[a-z0-9]{1,5}$", t) or re.search(r"\d", t):
        return True
    if re.fullmatch(r"[A-Z]{2,6}s?", t):
        return t.rstrip("s") not in COMMON_ACRONYMS
    if re.search(r"[a-z][A-Z]", t):                     # CamelCase: YouTube, PowerPoint
        return True
    words = t.split()
    return any(ntok(w) >= 2 and w.lower() not in STOP for w in words)


# ================================================================== harvesting
class Harvest:
    def __init__(self):
        self.terms = {}                                 # key (lower) -> entry
        self.corpus = []                                # (text, weight) for counting mentions
        self.aliases = {}                               # heard (lower) -> meant: from memory/speech.md, always applied
        self.soft_aliases = {}                          # mined from other notes: only when the heard form is odd

    def add(self, term, kind, source, weight=1.0, contexts=("general",), force=False):
        term = re.sub(r"\s+", " ", str(term)).strip(" .,;:!?\"'()[]{}")
        if len(term) < 2 or (not force and not is_unusual(term)):
            return
        k = term.lower()
        e = self.terms.get(k)
        if e is None:
            e = self.terms[k] = {"term": term, "kind": kind, "sources": [], "weight": 0.0, "contexts": []}
        elif term != e["term"] and sum(c.isupper() for c in term) > sum(c.isupper() for c in e["term"]):
            e["term"] = term                            # prefer the better-capitalized spelling
        if source not in e["sources"]:
            e["sources"].append(source)
        e["weight"] = max(e["weight"], weight)
        for c in contexts:
            if c not in e["contexts"]:
                e["contexts"].append(c)

    def prose(self, text, source, weight=1.0):
        """Pull names, acronyms, emails, domains, file names and identifiers out of free text."""
        if not text:
            return
        for bit in re.findall(r"`[^`\n]{3,}`|'[^'\n]{60,}'|@'[\s\S]*?'@", text):   # code pasted into notes
            text = text.replace(bit, " ")
            for m in re.finditer(r"\b[\w-]+\.(?:" + "|".join(CODE_EXTS) + r")\b|\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b", bit):
                self.add(m.group(0), "code", source, weight * 0.5, ("code",))
        self.corpus.append((text, weight))
        for m in re.finditer(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text):
            self.add(m.group(0).lower(), "email", source, weight + 2, force=True)
        for m in re.finditer(r"\b(?:https?://)?((?:[a-z0-9-]+\.)+(?:com|org|net|edu|io|ai|dev|app|gov|co|me|gg|tv))"
                             r"(?:/[\w./-]*)?", text, re.I):
            self.add(m.group(1).lower(), "domain", source, weight)
        for m in re.finditer(r"\b[\w-]+\.(?:" + "|".join(CODE_EXTS) + r")\b", text):
            self.add(m.group(0), "file", source, weight, ("code", "general"))
        for m in re.finditer(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b|\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b", text):
            self.add(m.group(0), "code", source, weight, ("code",))
        for m in re.finditer(r"\b[A-Z]{2,5} \d{3}[A-Z]?\b", text):                   # course codes: MATH 303
            self.add(m.group(0), "code-name", source, weight + 1, force=True)
        for m in re.finditer(r"\b(?:[A-Z]+\d+[A-Z\d]*|[A-Z]{2,} \d{3,5})\b", text):      # X2D, RTX 5050
            self.add(m.group(0), "model", source, weight)
        for m in re.finditer(r"\b[A-Z]{2,6}s?\b", text):
            self.add(m.group(0), "acronym", source, weight)
        for m in re.finditer(r"\b[A-Z]?[a-z]+(?:[A-Z][a-z0-9]+)+\b", text):              # CamelCase
            self.add(m.group(0), "name", source, weight)

    def proper_nouns(self):
        """Capitalized words (and runs of them) that are rarely written lowercase: names and places."""
        caps, lower, runs = Counter(), Counter(), Counter()
        for text, w in self.corpus:
            for sent in re.split(r"(?<=[.!?:\n])\s+|\n", text):
                words = re.findall(r"[A-Za-z][A-Za-z'’]*", sent)
                run = []
                for i, wd in enumerate(words):
                    if "'" in wd or "’" in wd:               # I'm, I'll, Claude's: not names
                        if len(run) >= 2:
                            runs[" ".join(run)] += w
                        run = []
                        continue
                    if wd[0].isupper() and not wd.isupper():
                        if i > 0:
                            caps[wd] += w
                        run.append(wd)
                    else:
                        lower[wd.lower()] += w
                        if len(run) >= 2:
                            runs[" ".join(run)] += w
                        run = []
                if len(run) >= 2:
                    runs[" ".join(run)] += w
        for wd, n in caps.items():
            if n >= 2 and lower[wd.lower()] < n / 3 and wd.lower() not in STOP:
                self.add(wd, "name", "text", min(3.0, 0.5 + n / 4))
        for phrase, n in runs.items():
            parts = phrase.split()
            if n >= 2 and len(parts) <= 4 and parts[0].lower() not in STOP:
                self.add(phrase, "name", "text", min(3.0, 0.5 + n / 4))

    def mishearings(self, text, trusted=False):
        """'"heard" = meant' lines -> aliases, and the meant word as a term. memory/speech.md is trusted; in
        other memory files only lines about speech recognition count, and only when heard and meant sound alike
        ('"iPhone model" = X2D' is a note about one conversation, not a mishearing to fix everywhere)."""
        for line in text.splitlines():
            if not line.lstrip().startswith(("-", "*")):
                continue                               # bullets only (not a file's own explanation)
            about_speech = bool(re.search(r"mishear|misheard|recogni[sz]|voice[- ]to[- ]text|garble|"
                                          r"sounds? like|transcri", line, re.I))
            for m in re.finditer(r'((?:"[^"\n]{1,40}"\s*(?:,|/|or)?\s*)+)\s*(?:=|->|→|means|meant)\s*'
                                 r'([^.;(\n]{1,48})', line):
                meant = re.sub(r"\s+", " ", m.group(2)).strip(" ,'\"")
                meant = re.split(r"\s+(?:\(|--|—|-\s)|,", meant)[0].strip()
                if not meant or len(meant.split()) > 5 or re.search(r"[:\\/(){}=]|https?", meant):
                    continue
                for heard in re.findall(r'"([^"\n]{1,40})"', m.group(1)):
                    h = heard.strip().lower()
                    if not h or h == meant.lower() or len(h.split()) > 5:
                        continue
                    hw, mw = set(re.findall(r"\w+", h)), set(re.findall(r"\w+", meant.lower()))
                    if hw <= mw:
                        continue                       # "play coldplay" = their Coldplay playlist: a clarification
                    rare = {w for w in hw if ntok(w) >= 2 and w not in STOP}
                    if not trusted and (not rare or rare & mw):
                        continue                       # needs an odd word that the meant side doesn't share
                    if not trusted and not re.search(r"[A-Z]|\s", meant):
                        continue                       # "Task Manager" = taskmgr: a command, not a mishearing
                    alike = similar(sound_key(h), sound_key(meant))
                    if not trusted and not (alike >= 0.6 or (about_speech and alike >= 0.4)):
                        continue
                    (self.aliases if trusted else self.soft_aliases)[h] = meant
                    self.add(meant, "name", "memory", 3.0)


def _read(p: Path, limit=400_000) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="replace")[:limit]
    except Exception:
        return ""


def _start_apps():
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                            "Get-StartApps | Select-Object -ExpandProperty Name | ConvertTo-Json -Compress"],
                           capture_output=True, text=True, timeout=25, creationflags=NO_WINDOW)
        names = json.loads(r.stdout or "[]")
        return [names] if isinstance(names, str) else list(names)
    except Exception:
        return []


def _git(*args, cwd=HERE):
    try:
        r = subprocess.run(["git", *args], capture_output=True, text=True, timeout=10, cwd=cwd,
                           creationflags=NO_WINDOW)
        return r.stdout.strip()
    except Exception:
        return ""


def _code_roots():
    """This program plus git projects in the usual places (two levels deep)."""
    home = Path.home()
    roots, seen = [HERE], {HERE.resolve()}
    for base in (home / "Documents", home / "OneDrive" / "Documents", home / "source" / "repos", home / "Projects",
                 home / "OneDrive" / "Documents" / "Projects", home / "Desktop"):
        try:
            for d in list(base.iterdir()) + [x for y in base.iterdir() if y.is_dir() for x in y.iterdir()]:
                if d.is_dir() and (d / ".git").exists() and d.resolve() not in seen:
                    seen.add(d.resolve())
                    roots.append(d)
        except Exception:
            continue
    return roots[:12]


SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "models", "voice", "backups", "dist", "build",
             "bin", "obj", ".idea", ".vs", "site-packages", "tools-libs", "conversations", "screen", "uploads"}
DEF_RE = re.compile(r"^\s*(?:def|class|function|async def)\s+([A-Za-z_]\w{2,})|^([A-Z][A-Z0-9_]{3,})\s*=", re.M)


def _code(h: Harvest, root: Path):
    h.add(root.name, "project", "code", 2.0, ("code", "general"), force=True)
    files = 0
    for dirpath, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for n in names:
            if files > 600:
                return
            ext = n.rsplit(".", 1)[-1].lower() if "." in n else ""
            if ext not in CODE_EXTS:
                continue
            files += 1
            h.add(n, "file", "code", 1.0, ("code",), force=True)
            if ext in ("py", "js", "ts", "cs", "ps1", "java", "go", "rs") and files < 300:
                for m in DEF_RE.finditer(_read(Path(dirpath) / n, 300_000)):
                    ident = m.group(1) or m.group(2)
                    if "_" in ident or re.search(r"[a-z][A-Z]", ident) or ident.isupper():
                        h.add(ident, "code", "code", 0.6, ("code",), force=True)


def build(settings: dict = None, log=print) -> dict:
    """Harvest everything, rank it, and write workspace/vocab.json. Returns the dictionary."""
    t0 = time.time()
    h = Harvest()
    mem = WORKSPACE / "memory"
    for name, w in (("permanent.md", 3.0), ("about-user.md", 3.0), ("learned.md", 2.0), ("sessions.md", 2.0),
                    ("speech.md", 3.0), ("spotify.md", 1.5)):
        text = _read(mem / name)
        h.prose(text, f"memory/{name}", w)
        if name in ("speech.md", "learned.md", "permanent.md"):
            h.mishearings(text, trusted=name == "speech.md")
    h.prose(_read(WORKSPACE / "CLAUDE.md"), "CLAUDE.md", 1.0)
    h.prose(_read(WORKSPACE / "instructions.md"), "instructions.md", 1.0)

    now = time.time()                                   # conversations: what the user says counts most, recent most
    for f in sorted((WORKSPACE / "conversations").glob("*.jsonl"))[-400:]:
        age_days = max(0.0, (now - f.stat().st_mtime) / 86400)
        decay = 0.5 ** (age_days / 45)
        for line in _read(f, 2_000_000).splitlines():
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("type") != "msg":
                continue
            who = r.get("role")
            w = (3.0 if who == "user" else 1.0) * decay
            h.prose(str(r.get("text", ""))[:4000], "conversations", w)

    for sk in sorted((WORKSPACE / "skills").glob("*/skill.json")):
        try:
            j = json.loads(_read(sk))
        except Exception:
            continue
        h.prose(f"{j.get('name', '')}. {j.get('description', '')}", "skills", 1.5)
    lib = WORKSPACE / "skills" / "spotify-play-by-name" / "library.json"
    try:
        for it in json.loads(_read(lib)).get("items", [])[:400]:
            h.add(it.get("name", ""), "music", "spotify", 1.5)
    except Exception:
        pass

    for app in _start_apps():
        h.add(app, "app", "start menu", 0.8)
    home = Path.home()
    for base in (home / "Documents", home / "OneDrive" / "Documents", home / "Desktop", home / "OneDrive" / "Desktop"):
        try:
            for d in base.iterdir():
                if d.is_dir() and not d.name.startswith((".", "~", "My ")):
                    h.add(d.name, "folder", "folders", 0.8)
        except Exception:
            continue

    name, email = _git("config", "user.name"), _git("config", "user.email")
    if email and "@" in email and "noreply" not in email:
        h.add(email.lower(), "email", "git", 4.0, force=True)
    remote = _git("remote", "get-url", "origin")
    m = re.search(r"github\.com[/:]([\w.-]+)/([\w.-]+?)(?:\.git)?$", remote or "")
    if m:
        h.add(m.group(1), "handle", "git", 2.0, force=True)
        h.add("github.com", "domain", "git", 1.5, force=True)
    for root in _code_roots():
        _code(h, root)
    h.proper_nouns()

    s = settings or {}
    pinned = [str(w) for w in s.get("speech_words", [])]
    for w in pinned:                                    # the user's own words: always known, never duplicated
        h.add(w, "pinned", "settings", 9.0, ("general", "code"), force=True)

    # mentions: how often each term actually comes up (user's own words weigh most)
    buckets = {}
    for t, w in h.corpus:                              # a few big texts by weight: fast to search
        buckets.setdefault(round(w * 2) / 2, []).append(t)
    blobs = [("\n".join(ts), w) for w, ts in buckets.items()]
    blobs_low = [(b.lower(), w) for b, w in blobs]
    for k in [k for k, e in h.terms.items() if e["kind"] == "acronym"]:
        word = h.terms[k]["term"].rstrip("s")
        low = sum(w * len(re.findall(r"(?<![\w.])" + re.escape(word.lower()) + r"(?![\w])", b)) for b, w in blobs)
        caps = sum(w * len(re.findall(r"(?<![\w.])" + re.escape(word) + r"s?(?![\w])", b)) for b, w in blobs)
        if low >= max(2.0, caps / 3):
            del h.terms[k]                             # NEVER, ONLY, TODAY: shouting, not an acronym
    for e in h.terms.values():
        k = e["term"].lower()
        pat = re.compile(r"(?<![\w])" + re.escape(k) + r"(?![\w])")
        n = 0.0
        for text, w in blobs_low:
            if k in text:
                n += w * len(pat.findall(text))
        e["mentions"] = round(n, 2)
        e["score"] = round(e["weight"] * (1 + math.log1p(n)) * (2.0 if n >= 1 else 0.6), 3)
        e["tokens"] = ntok(e["term"])
    ranked = sorted(h.terms.values(), key=lambda e: -e["score"])
    entries = [e for e in ranked if e["kind"] not in ("code", "file")][:MAX_ENTRIES] +               [e for e in ranked if e["kind"] in ("code", "file")][:MAX_CODE]
    entries.sort(key=lambda e: -e["score"])
    fixes = {str(k).lower() for k in s.get("speech_fixes", {})}
    aliases = {k: v for k, v in h.aliases.items() if k not in fixes}   # speech_fixes win
    soft = {k: v for k, v in h.soft_aliases.items() if k not in fixes and k not in aliases}
    data = {"built": time.time(), "entries": entries, "aliases": aliases, "soft_aliases": soft}
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    tmp = VOCAB_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, VOCAB_FILE)
    log(f"Personal vocabulary: {len(entries)} words, {len(aliases)} known mishearings ({time.time() - t0:.1f}s).")
    return data


# ================================================================== using it
class Vocab:
    """The live dictionary: builds itself in the background, picks the prompt, corrects transcripts."""

    def __init__(self, settings_fn, log=print):
        self.settings, self.log = settings_fn, log
        self.data = {"entries": [], "aliases": {}}
        self.mtime = None
        self.building = False
        self._cache = {}
        self.reload()

    def reload(self):
        try:
            m = VOCAB_FILE.stat().st_mtime
            if m != self.mtime:
                self.data, self.mtime, self._cache = json.loads(VOCAB_FILE.read_text(encoding="utf-8")), m, {}
        except Exception:
            pass

    def rebuild(self, why="", wait=False):
        """Rebuild in the background (startup, every few hours, after a conversation's wrap-up)."""
        if self.building:
            return
        self.building = True

        def run():
            try:
                with _LOCK:
                    build(dict(self.settings().data) if hasattr(self.settings(), "data") else {}, self.log)
                self.reload()
            except Exception as e:
                self.log(f"Personal vocabulary build failed ({why}): {e!r}")
            finally:
                self.building = False
        if wait:
            run()
        else:
            threading.Thread(target=run, daemon=True, name="vocab").start()

    def maybe_rebuild(self):
        built = self.data.get("built", 0)
        if not self.building and time.time() - built > REBUILD_EVERY_S:
            self.rebuild("scheduled")

    # ---- context
    @staticmethod
    def context(fg_app: str, recent: str) -> str:
        app = (fg_app or "").lower().removesuffix(".exe")
        talk = len(CODE_TALK_RE.findall(recent or ""))
        if app in CODE_APPS or (app in SOFT_CODE_APPS and talk >= 2) or talk >= 4:
            return "code"
        return "general"

    # ---- priming
    def prompt(self, base: str, ctx: str = "general", recent: str = "") -> str:
        """base (command words + the user's speech_words) plus as many useful personal words as fit."""
        self.reload()
        key = (base, ctx, hash(recent[-1500:]))
        if key in self._cache:
            return self._cache[key]
        base = base.rstrip()
        if base and base[-1] not in ".!?":
            base += "."
        low = (recent or "").lower()
        have = {w.strip(" .,").lower() for w in re.split(r"[,.]\s*", base)}
        wrong = {h.lower() for h in [*self.data.get("aliases", {}), *self.data.get("soft_aliases", {})]}
        scored = []
        for e in self.data.get("entries", []):
            t = e["term"]
            if t.lower() in have or e["kind"] == "pinned" or t.lower() in wrong:
                continue
            s = e["score"]
            if low and t.lower() in low:
                s *= 4                                 # it's what we're talking about
            code = "code" in e["contexts"]
            general = "general" in e["contexts"]
            if ctx == "code":
                s *= 3 if code else 0.7
            elif not general:
                continue                               # identifiers stay out of everyday speech
            scored.append((s, t, e.get("tokens") or ntok(t)))
        scored.sort(key=lambda x: -x[0])

        def render(picked):
            if ctx != "code":
                return base + (" " + ", ".join(picked) + "." if picked else "")
            files = [t for t in picked if re.search(r"\.\w+$", t) and "@" not in t]
            idents = [t for t in picked if t not in files and re.search(r"_|[a-z][A-Z]", t)]
            rest = [t for t in picked if t not in files and t not in idents]
            text = base + (" " + ", ".join(rest) + "." if rest else "")
            if files:
                text += " Files: " + ", ".join(files) + "."
            if idents:
                text += " In the code: " + ", ".join(idents) + "."
            return text

        base_words = set(re.findall(r"[\w@.'-]+", base.lower()))
        picked, words = [], set()
        for _, t, n in scored:
            tw = set(t.lower().split())
            if len(tw) == 1 and (t.lower() in base_words or any(t.lower() in p.lower().split() for p in picked)):
                continue                               # "Abbey" when "Abbey Road" is already in
            trial = picked + [t]
            if ntok(render(trial)) > PROMPT_TOKENS:
                if ntok(render(picked)) > PROMPT_TOKENS - 4:
                    break
                continue
            picked = trial
            words |= tw
        text = render(picked)
        self._cache = {key: text}
        return text

    # ---- correction
    def correct(self, text: str, ctx: str = "general", recent: str = "", code_dictation=True) -> str:
        if not text or not text.strip():
            return text
        self.reload()
        out = text
        out = self._unglue(out, ctx)
        out = self._aliases(out)
        out = self._emails_domains(out)
        out = self._spelled(out)
        out = self._joined(out, ctx, recent)
        out = self._near_misses(out)
        if ctx == "code" and code_dictation:
            out = spoken_code(out, self._files(), self._idents(recent))
        return out

    def _entries(self):
        return self.data.get("entries", [])

    def _files(self):
        return {letters(e["term"]): e["term"] for e in self._entries() if e["kind"] == "file"}

    def _idents(self, recent):
        low = (recent or "").lower()
        return {e["term"] for e in self._entries() if e["kind"] == "code"
                and (e["term"].lower() in low or e["term"].lower().replace("_", " ") in low)}

    def _unglue(self, text, ctx):
        """Words Whisper glued together under CamelCase priming: TickTickTask -> TickTick Task,
        OpenDesmos -> Open Desmos. Known words (TickTick, PowerShell) stay as they are. In a coding context
        only spoken-case glue (SnakeCaseBuildPrompt) is split, so real identifiers survive."""
        known = {e["term"].lower(): e["term"] for e in self._entries() if " " not in e["term"]}

        def split(m):
            w = m.group(0)
            if w.lower() in known:
                return w
            segs = re.findall(r"[A-Z][a-z0-9']*|[a-z0-9']+", w)
            if len(segs) < 2:
                return w
            if ctx == "code" and segs[0].lower() not in ("snake", "camel", "pascal", "kebab", "constant"):
                return w
            out, i = [], 0
            while i < len(segs):                       # keep known words whole: TickTick + Task
                for n in range(len(segs) - i, 0, -1):
                    piece = "".join(segs[i:i + n])
                    if n > 1 and piece.lower() in known:
                        out.append(known[piece.lower()])
                        i += n
                        break
                else:
                    out.append(segs[i])
                    i += 1
            if len(out) < 2:
                return w
            words = [out[0]] + [o if (o.lower() in known or o.isupper()) else o.lower() for o in out[1:]]
            return " ".join(words)
        return re.sub(r"\b[A-Z][a-z0-9']+(?:[A-Z][a-z0-9']+)+\b", split, text)

    def _aliases(self, text):
        pairs = [(h, m, True) for h, m in self.data.get("aliases", {}).items()] +                 [(h, m, False) for h, m in self.data.get("soft_aliases", {}).items()]
        for heard, meant, trusted in sorted(pairs, key=lambda x: -len(x[0])):
            if not trusted and not rare_phrase(heard):
                continue                               # all-common words ("iPhone model"): too risky to rewrite
            text = re.sub(r"(?<![\w])" + re.escape(heard) + r"(?![\w])", meant, text, flags=re.I)
        return text

    def _emails_domains(self, text):
        known = [e["term"] for e in self._entries() if e["kind"] == "email"]

        providers = ("gmail", "outlook", "hotmail", "yahoo", "icloud", "proton", "protonmail", "live", "aol")

        def em(m):
            if m.group(3).lower() not in providers and "@" not in m.group(0):
                return m.group(0)
            words, domain = m.group(2).split(), f"{m.group(3).lower()}.{m.group(4).lower()}"
            # the user part is the last 1-4 words: as many as make a known address, else just the last one
            options = []
            for n in range(1, min(4, len(words)) + 1):
                got = "".join(words[-n:]).lower() + "@" + domain
                for k in known:
                    options.append((similar(k, got), -n, n, k))
            if options:
                sim, _, n, best = max(options)         # the closest match; on a tie, the fewest words
                if sim >= 0.8:
                    return m.group(1) + " ".join(words[:-n] + [best])
            return m.group(1) + " ".join(words[:-1] + [words[-1].lower() + "@" + domain])
        text = re.sub(r"(^|\W)((?:[\w.]+ ){0,3}[\w.]+)\s*(?:\bat\b|@)\s*([a-z]+)\s*(?:\bdot\b|\.)\s*"
                      r"(com|org|net|edu|io|me)\b", em, text, flags=re.I)
        text = re.sub(r"\b([a-z0-9-]+) dot (com|org|net|edu|io|ai|dev|app|gov)\b",
                      lambda m: f"{m.group(1).lower()}.{m.group(2).lower()}", text, flags=re.I)
        return text

    def _spelled(self, text):
        acr = {e["term"].upper(): e["term"] for e in self._entries() if re.fullmatch(r"[A-Z0-9]{2,6}", e["term"])}

        def sp(m):
            joined = re.sub(r"[\s.]", "", m.group(0)).upper()
            return acr.get(joined, m.group(0))
        return re.sub(r"\b(?:[A-Za-z0-9]\.? ){1,5}[A-Za-z0-9]\.?(?!\w)", sp, text)

    def _joined(self, text, ctx, recent):
        """Words recognition split up: 'tick tick' -> TickTick, 'new york' -> New York."""
        targets = {}
        for e in self._entries():
            t = e["term"]
            if e["kind"] in ("code", "file", "project", "folder", "app") and ctx != "code":
                continue                               # "hey claude" must never become the hey-claude folder
            low = (recent or "").lower()
            distinctive = t.count("_") >= 2 or len(letters(t)) >= 12        # speech_hotwords, list_undone_tasks
            if e["kind"] == "code" and not distinctive and t.lower() not in low \
                    and t.lower().replace("_", " ") not in low:
                continue                               # short identifiers only once they're being talked about
            if e["kind"] in ("project", "folder", "app") and "-" in t:
                continue                               # "hey claude" -> hey-claude is never what was meant
            key = letters(t)
            if len(key) < 5 or key in PROTECTED:
                continue
            if " " in t and e["kind"] not in ("pinned", "music", "code-name", "model"):
                continue                               # recasing a phrase: only the user's own words
            targets.setdefault(key, t)
        if not targets:
            return text
        parts = re.split(r"(\s+)", text)               # words at even indexes, the spacing between them kept
        words, gaps = parts[0::2], parts[1::2] + [""]
        out, i = [], 0
        while i < len(words):
            hit = None
            for n in (4, 3, 2, 1):
                if i + n > len(words) or any("\n" in g for g in gaps[i:i + n - 1]):
                    continue
                chunk = words[i:i + n]
                key = letters("".join(chunk))
                t = targets.get(key)
                if t and n > 1 and " " not in t and chunk[0].lower() in VERBS:
                    continue                           # "open notepad" is a command, not OpenNotepad
                if t and (n > 1 or chunk[0].strip(".,!?;:'\"") != t):
                    same = " ".join(chunk).lower().strip(".,!?;:'\"") == t.lower()
                    if same and " " not in t and not re.search(r"[a-z][A-Z]|\d", t):
                        continue                       # recase one word only if it's CamelCase or has digits
                    if n == 1 and chunk[0].strip(".,!?;:'\"").lower() != t.lower():
                        continue                       # recase one word only if it's an unusual one
                    tail = re.search(r"[.,!?;:'\"]+$", chunk[-1])
                    hit = (n, t + (tail.group(0) if tail else ""))
                    break
            if hit:
                out.append(hit[1] + gaps[i + hit[0] - 1])
                i += hit[0]
            else:
                out.append(words[i] + gaps[i])
                i += 1
        return "".join(out)

    def _near_misses(self, text):
        """An unusual word recognized with a slightly wrong spelling (Kalamazu -> Kalamazoo)."""
        cands = [e["term"] for e in self._entries()
                 if " " not in e["term"] and e["term"].isalpha() and len(e["term"]) >= 6 and e.get("tokens", 2) >= 2]
        if not cands:
            return text
        by_key = {}
        for c in cands:
            by_key.setdefault(sound_key(c), []).append(c)

        def fix(m):
            w = m.group(0)
            if len(w) < 6 or w.lower() in STOP or ntok(w) < 2:
                return w                               # ordinary words are left alone
            best, score = None, 0.0
            for key, terms in by_key.items():
                ks = similar(sound_key(w), key)
                if ks < 0.8:
                    continue
                for t in terms:
                    s = 0.5 * ks + 0.5 * similar(w.lower(), t.lower())
                    if s > score and abs(len(t) - len(w)) <= max(2, len(t) // 4):
                        best, score = t, s
            wl = w.lower()
            if best and (wl.startswith(best.lower()) or best.lower().startswith(wl)):
                return w                               # Sonnets, Desmos': the word itself, inflected
            if best and score >= 0.84 and best.lower() != w.lower():
                return best + w[len(w.rstrip("'s")):] if w.endswith("'s") else best
            return w
        text = re.sub(r"[A-Za-z][A-Za-z']+", fix, text)

        # names of 2-3 words with an unusual one in them: "Bamboo Lab" -> Bambu Lab
        wrong = {h.lower() for h in [*self.data.get("aliases", {}), *self.data.get("soft_aliases", {})]}
        multi = [e["term"] for e in self._entries() if e["kind"] in ("pinned", "music", "name")
                 and 2 <= len(e["term"].split()) <= 3 and rare_phrase(e["term"]) and e["term"][0].isupper()
                 and e["term"].lower() not in wrong]   # never "correct" toward a known mishearing
        if not multi:
            return text
        parts = re.split(r"(\s+)", text)
        words, gaps = parts[0::2], parts[1::2] + [""]
        i, out = 0, []
        while i < len(words):
            done = False
            for t in sorted(multi, key=len, reverse=True):
                n = len(t.split())
                chunk = words[i:i + n]
                if len(chunk) < n or chunk[0].lower() in STOP:
                    continue
                got = " ".join(w.strip(".,!?;:") for w in chunk)
                if got.lower() == t.lower():
                    continue                           # only the case differs: leave it
                # only the unusual words may differ; ordinary ones must match ("least Sonnet" != "Fast Sonnet")
                if any(a.lower() != b.lower() and (ntok(a) < 2 or ntok(b) < 2 or b.lower() in STOP)
                       for a, b in zip(got.split(), t.split())):
                    continue
                la, sa = similar(letters(got), letters(t)), similar(sound_key(got), sound_key(t))
                if ((la >= 0.85 and sa >= 0.8) or (la >= 0.8 and sa >= 0.95)) \
                        and got.split()[-1].lower()[:2] == t.split()[-1].lower()[:2]:
                    tail = re.search(r"[.,!?;:]+$", chunk[-1])
                    out.append(t + (tail.group(0) if tail else "") + gaps[i + n - 1])
                    i += n
                    done = True
                    break
            if not done:
                out.append(words[i] + gaps[i])
                i += 1
        return "".join(out)


def rare_phrase(p: str) -> bool:
    return any(ntok(w) >= 2 and w.lower() not in STOP for w in re.findall(r"[\w']+", p)) or bool(re.search(r"\d", p))


# ================================================================== spoken code (coding context only)
SYMBOLS = [
    (r"\bopen (?:paren|parenthesis)\b ?", "("), (r" ?\bclose (?:paren|parenthesis)\b", ")"),
    (r"\bopen (?:square )?bracket\b ?", "["), (r" ?\bclose (?:square )?bracket\b", "]"),
    (r"\bopen (?:curly )?brace\b ?", "{"), (r" ?\bclose (?:curly )?brace\b", "}"),
    (r" ?\b(?:double equals|equals equals)\b ?", " == "), (r" ?\bnot equals?\b ?", " != "),
    (r" ?\bequals sign\b ?", " = "), (r"\bbacktick\b", "`"),
    (r"\bhash(?:tag)? sign\b ?", "#"), (r" ?\barrow function\b ?", " => "),
]


def _case(style, words):
    ws = [w.lower() for w in words]
    if style == "snake":
        return "_".join(ws)
    if style == "kebab":
        return "-".join(ws)
    if style in ("constant", "screaming snake", "all caps"):
        return "_".join(ws).upper()
    if style == "pascal":
        return "".join(w.title() for w in ws)
    return ws[0] + "".join(w.title() for w in ws[1:])          # camel


def spoken_code(text: str, files: dict, idents: set) -> str:
    """Spoken code -> written code, only for explicit code words, so ordinary sentences pass through."""
    # "snake case speech hotwords" / "camel case get user name" (up to 5 words)
    # (Whisper often writes "snakecase," as one word, with a comma after it)
    text = re.sub(r"\b(snake|camel|pascal|kebab|constant|screaming snake|all caps) ?case[,:]? "
                  r"((?:[A-Za-z0-9_]+[ ,]*){1,5}?)(?=[.!?;]|$)",
                  lambda m: _case(m.group(1).lower(), re.findall(r"[A-Za-z0-9]+", m.group(2).replace("_", " "))),
                  text, flags=re.I)
    # "fix command underscore two" -> fix_command_two
    text = re.sub(r"(\w+)(?: underscore (\w+))+", lambda m: re.sub(r" underscore ", "_", m.group(0)), text)
    text = re.sub(r"\b(?:dash dash|double dash) ([a-z][\w-]*)", r"--\1", text, flags=re.I)
    # "hey claude dot py" -> hey_claude.py when that file exists, else "config dot json" -> config.json
    ext_alt = "|".join(sorted((re.escape(k) for k in SPOKEN_EXT), key=len, reverse=True))

    def fname(m):
        words, ext = m.group(1).split(), SPOKEN_EXT[m.group(2).lower()]
        for n in range(min(4, len(words)), 0, -1):
            stem = words[-n:]
            key = letters("".join(stem) + ext)
            if key in files:
                return " ".join(words[:-n] + [files[key]])
        return " ".join(words[:-1] + [words[-1] + "." + ext])
    text = re.sub(r"((?:[\w-]+ ){0,3}[\w-]+) dot (" + ext_alt + r")\b", fname, text, flags=re.I)

    # file names Whisper wrote almost right: hey-claude.py, approvalgate.py, heyclaw.py -> the real file
    def near_file(m):
        got = m.group(0)
        if got in files.values():
            return got
        key = letters(got)
        if key in files:
            return files[key]
        ext = got.rsplit(".", 1)[-1].lower()
        same_ext = [f for f in files.values() if f.lower().endswith("." + ext)]
        best = max(same_ext, key=lambda f: similar(letters(f), key), default=None)
        return best if best and similar(letters(best), key) >= 0.78 else got
    text = re.sub(r"(?<![\w/\\.-])[A-Za-z][\w-]*\.(?:" + "|".join(CODE_EXTS) + r")\b", near_file, text)
    for pat, rep in SYMBOLS:
        text = re.sub(pat, rep, text, flags=re.I)
    # identifiers being discussed: "speech hotwords" -> speech_hotwords
    for ident in sorted(idents, key=len, reverse=True):
        if letters(ident) in PROTECTED:
            continue                                   # the wake phrase is never rewritten
        parts = ident.lower().split("_")
        if len(parts) >= 2 and all(parts):             # "_send_it" has an empty part: it would glue "Yes, send it"
            text = re.sub(r"(?<![\w])" + r"[ _]".join(map(re.escape, parts)) + r"(?![\w])", ident, text, flags=re.I)
    return re.sub(r"(?<=\S)[ \t]{2,}(?=\S)", " ", text).strip()


# ================================================================== command line
def _settings_file():
    try:
        return json.loads(_read(WORKSPACE / "settings.json"))
    except Exception:
        return {}


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "show"
    if cmd == "build":
        build(_settings_file())
    elif cmd == "show":
        d = json.loads(_read(VOCAB_FILE) or "{}")
        for e in d.get("entries", [])[: int(sys.argv[2]) if len(sys.argv) > 2 else 60]:
            print(f"{e['score']:7.2f}  {e['term']:<36} {e['kind']:<9} {','.join(e['contexts']):<13} "
                  f"{e.get('mentions', 0):6}  {', '.join(e['sources'])[:50]}")
        print(f"\n{len(d.get('entries', []))} words, aliases: {d.get('aliases', {})}")
    elif cmd in ("prompt", "correct"):
        class _S:
            data = _settings_file()
        v = Vocab(lambda: _S, print)
        base = "Hey Claude. " + ", ".join(_S.data.get("speech_words", []))
        if cmd == "prompt":
            ctx = sys.argv[2] if len(sys.argv) > 2 else "general"
            p = v.prompt(base, ctx)
            print(p, f"\n\n[{ntok(p)} tokens]")
        else:
            ctx = sys.argv[3] if len(sys.argv) > 3 else "general"
            print(v.correct(sys.argv[2], ctx, sys.argv[2]))
