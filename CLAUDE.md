# Developing Hey Claude

These rules are for working on this repository's code. (A Hey Claude assistant session running in `workspace\`
also sees this file; for it, only the README rule matters, when it edits its own code.)

## Every commit updates the README

- Before each commit, check that `README.md` still matches the code: features, voice commands, settings (names,
  defaults, ranges in `DEFAULT_SETTINGS` / `Settings.reload()` in `hey_claude.py`), numbers and timings, the
  files table, and install steps. Update it in the same commit.
- If the chat window's look changed, re-take `docs/chat.png` and `docs/chat-listening.png`. The window is
  hidden from screen capture, so render `chatui/index.html` with made-up demo data instead (a fake
  `window.pywebview.api`, then `HC.recv({t: "init", ...})`), in headless Edge at 560 px wide, 2x scale.
  Never use real conversations.

## Commits

- Make commits with `git` in the terminal (`git add`, `git commit`), not the Claude app's commit button.
- Commit only when the user asks.
