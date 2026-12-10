# Developing Hey Claude

Rules for agents working on this repository's code (Claude Code in this folder). This is the shipped copy:
copy it to `CLAUDE.md` (git-ignored), which Claude Code loads, and add your own notes there.

**`CLAUDE.md` and this file are twins.** Every time you edit `CLAUDE.md`, make the same edit here in the same
change, leaving out anything personal or specific to one user (their apps, devices, places, history, private
file contents). Everything else stays word for word.

Hey Claude's own assistant sessions run in `workspace\` and Claude Code also loads `CLAUDE.md` from parent
folders, so they read this file too. If you're the assistant: only "Self-knowledge" below applies to you, when
you edit your own code. Its own instructions are in `workspace\CLAUDE.md`.

## Map

- `hey_claude.py`: listener, wake word, `route()`, `ClaudeSession` (one warm `claude -p` per model), voice,
  `LocalActions` (instant commands), settings (`DEFAULT_SETTINGS` + `Settings.reload()`), `ensure_workspace()`.
- `hud.py` (pill, classic Tk chat), `webchat.py` + `chat_window.py` + `chatui\` (WebView2 chat window),
  `skills.py`, `clock.py` / `clock_engine.py`, `approval_gate.py` (PreToolUse hook), `relaunch.py`, `tray.py`,
  `voiceid.py`, `headsup.py`, `mute_watch.py`, `audioduck.py`, `vocab.py` (personal voice dictionary).
- `workspace\` holds the user's private files. Only `workspace\CLAUDE.example.md` and
  `workspace\instructions.example.md` are tracked.
- Logs go to `hey-claude.log`.

## Every commit updates the README

- Before each commit, check that `README.md` still matches the code: features, voice commands, settings (names,
  defaults, ranges), numbers and timings, the shipped-skills table, the files table, and install steps. Update it
  in the same commit.
- A new setting goes in four places: `DEFAULT_SETTINGS`, the validation in `Settings.reload()`, the README
  settings table, and the settings list in `workspace\CLAUDE.example.md`.
- If the chat window's look changed, re-take `docs/chat.png` and `docs/chat-listening.png`:
  - The window is excluded from screen capture (`WDA_EXCLUDEFROMCAPTURE`), so a real screenshot shows nothing.
    Render `chatui\index.html` with made-up demo data instead. Never use real conversations.
  - Copy `chatui\*` to a scratch folder. Add a `demo.js` that sets a fake `window.pywebview = {api: Proxy(...)}`
    (async stubs), dispatches `pywebviewready`, then calls `HC.recv({t: "init", msgs, labels, theme, usage,
    pick, net: true, status})`. Include it after `clock.js`.
  - For the listening shot, also send
    `HC.recv({t: "status", state: "listen", title: "Listening…", detail: "“...”"})`.
  - Render with headless Edge at 560×860, 2× scale. Launch it from PowerShell with
    `Start-Process -Wait` and a fresh `--user-data-dir` each time. Launched from Git Bash it detaches and
    often writes nothing.

## Commits

- Commit only when the user asks. Use `git` in the terminal (`git add`, `git commit`, `git push origin main`),
  not the Claude app's commit button.
- `.gitattributes` stores text as LF. Python on Windows writes CRLF by default; that's fine on disk, since git
  normalizes it.
- Before committing, scan the staged files for personal data (see Privacy).

## Privacy: nothing personal ships

- Personal data stays in git-ignored files: `workspace\CLAUDE.md`, `instructions.md`, `memory\`,
  `settings.json`, `conversations\`, `skills\`, `voiceprint.json`, skill `config.json` / `token.json` /
  `library.json`.
- When something useful is personal, ship an `*.example.*` copy with made-up values and create the real file on
  first run (see `ensure_workspace()`). Examples: `CLAUDE.example.md`, `instructions.example.md`,
  `weather\config.example.json`. Use made-up sample values like `["Priya", "Kalamazoo"]`, never the user's.
- Scan before every commit: names, school, location, devices, emails, phone numbers, account or list IDs,
  `C:\Users\<name>` paths, API keys and tokens. The public GitHub handle in LICENSE and the clone URLs is fine.

## Shipped skills (`skills-examples\`)

- Ship only skills that work on any Windows PC and expose nothing of the user's: no personal APIs, apps, devices
  or places (skills for one person's apps or hardware stay in their own `workspace\skills\`).
- Samples are copied to `workspace\skills\` only when that folder doesn't exist yet (fresh installs). They must
  work from there:
  - Python: `Path(__file__).resolve().parents[3]` is the Hey Claude folder.
  - PowerShell: `Join-Path $PSScriptRoot '..\..\..'` is the same folder.
  - Never hard-code the user's paths.
- Per-user values go in the skill's git-ignored `config.json`, with a shipped `config.example.json`.
- Never edit the user's live skills in `workspace\skills\` just to sync them with samples. Any change to a skill
  makes it untrusted again (the digest is in `skills-verified.json`).
- Test samples with the real loader. It prints anything disabled or needing approval:

  ```python
  skills.SkillBook(Path('skills-examples'), <empty json path>, Path('.venv/Scripts/python.exe')).load()
  ```

  Then call `.match("<phrase>")` on that SkillBook to check triggers.
- Keep the README's shipped-skills table in sync.

## Personal voice dictionary (`vocab.py`)

- It harvests the user's own words (memory, conversations, skills, Spotify, Start-menu apps, folders, git
  identity, code projects), keeps the unusual ones (Whisper's tokenizer needs 2+ pieces, or the word has an odd
  shape), and writes `workspace\vocab.json`. It primes Whisper's prompt (about 220 tokens; `speech_words`
  always first) and corrects transcripts in `fix_command()`.
- Settings always win: `speech_fixes` (whole-command fixes) run first, `speech_words` are pinned, and
  `personal_vocab` / `code_dictation` turn it off. Never let it rewrite "Hey Claude".
- It rebuilds at startup, every 6 hours, and after each conversation review. The review writes mishearings to
  `memory\speech.md` (`- "heard" = meant`). That file is trusted; mishearings mined from other notes must sound
  alike and contain an unusual word, so meanings ("this" = a project) never become rewrites.
- Any change to the correction rules gets two tests:
  - Run `correct()` over every real user message in `workspace\conversations\`. Every change it makes must be a
    real fix (ordinary words, commands and "Hey Claude" untouched).
  - Run the spoken A/B test: Kokoro speaks phrases with the user's words, then transcribe them with and without
    the dictionary, on both `large-v3-turbo` (GPU) and `small.en` (CPU).
- Debug with `python vocab.py show | prompt [code] | correct "text" [code] | build`, and
  `hey_claude.py --transcribe file.wav [--context "recent talk"]`.
- Comments and README examples use made-up names, never words from the user's own dictionary.

## Self-knowledge

Every change to how Hey Claude works (code, settings, skills) also updates what the assistant knows about
itself, in the same change:

- `workspace\CLAUDE.example.md` (shipped template).
- The "How you work" section of the user's private `workspace\CLAUDE.md`.
- `README.md` if the public behavior changed.

## Running and restarting

- Check syntax first: `.venv\Scripts\python.exe -m py_compile hey_claude.py`.
- Restart the running app gracefully by creating an empty `workspace\.restart`. It restarts once it's idle and
  logs `Ready.` in `hey-claude.log` (about 30 s). Wait for that line before saying it's back.
- Useful flags: `--debug`, `--say "text"`, `--transcribe file.wav`, `--screens`, `--demo`, `--verify-skills`.
- In shell commands, guard deletions on variables (`"${DIR:?}"/...`); the harness blocks unguarded `rm -rf $X`.

## Known open issues

- The approval hook is registered with `"timeout": 20` (`APPROVAL_HOOK_SETTINGS`), but `judge_allows()` in
  `approval_gate.py` waits up to 40 s for Haiku. Check what Claude Code does on a hook timeout, and align them.
- "unmute" is in `INSTANT_RE`, but `LocalActions.try_handle` has no handler, so it goes to a model. The
  mute card's chat note tells the user to say it.
- `workspace\CLAUDE.example.md` doesn't explain the `pip --target workspace\tools-libs` exemption. Only the
  private `workspace\CLAUDE.md` does.
- The comment on `pill_edge_block` in `DEFAULT_SETTINGS` says "chat is the active window"; the code (`hud.py`
  `_edge_blocked`) blocks whenever the chat is visible.
- `installer-skill\listing\` images show the older chat design.
