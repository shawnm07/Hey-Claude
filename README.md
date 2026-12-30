# Hey Claude!

**A local "Hey Claude" wake word for Windows that hands your spoken (or typed) commands to Claude Code.**

Say *"Hey Claude, close Chrome"*, *"Hey Claude, what's on my calendar today?"* or *"Hey Claude, add this to my tasks"*.
Speech recognition and the voice run on your laptop. Only the words after "Hey Claude" (and, when you
point at the screen, screenshots) go to Claude. Simple things happen instantly. Everything else goes to an
always-warm Claude Code session (Haiku, Sonnet or Opus, picked for the job), which can actually *do* things on
your computer: open apps, run PowerShell, use your Claude connectors. Then it answers out loud.

There's also a small chat window: tap **F20** (or click the pill) to type to it, scroll back through the
conversation, or hold **F20** to talk.

<p align="center">
  <img src="docs/chat.png" width="430" alt="The chat window: spoken and typed messages, a formatted reply, and Claude working on the next request">
  &nbsp;
  <img src="docs/chat-listening.png" width="430" alt="Saying Hey Claude while the chat is open: the text box becomes a listening panel">
</p>

---

## What it does

- **Wake word, fully local.** [faster-whisper](https://github.com/SYSTRAN/faster-whisper) (`tiny.en` to spot
  "Hey Claude" fast, then a bigger model to confirm and transcribe). A chime and a pill appear as soon as it hears you.
- **GPU speech recognition.** With an NVIDIA GPU and while plugged in, commands are transcribed by
  `large-v3-turbo` on the GPU (about 0.25 s; 1% word errors on a noisy test set). On battery it switches to
  `small.en` on the CPU (about 1 s, 3% errors) so the GPU can power down (`speech_device`: auto / gpu / cpu).
  Recognition is primed with the command words plus your own `speech_words` (names, places, playlists), and
  whole-command mishearings ("Log." alone means "lock") are corrected (`speech_fixes`).
- **A personal voice dictionary that builds itself** (see below): the names, acronyms, apps, folders, playlists,
  email and code words on *your* computer, so they come out right, even said on their own. In a coding context it
  writes code: *"fix the bug in hey claude dot py"* becomes `fix the bug in hey_claude.py`.
  A false-wake filter (loudness, recognizer confidence, plus a tiny Haiku "was that meant for me?" check)
  quietly ignores roommates, videos and noise.
- **Keep talking.** It keeps collecting your command while you speak. Pauses are fine, and you have 9 s to start
  after "Hey Claude". A **check button** sends it now; **X** or Esc cancels. The pill drops the moment the wake
  word is spotted, and `wake_sensitivity` (normal / high / max) sets how far away and how loud the room can be.
- **Acts the moment a simple command is complete.** "Sleep", "pause", "next song", "set volume to 20", or a skill
  like "lock": when what you said is already a complete instant command or skill, it runs 0.4 s after you stop
  instead of waiting out the pause window (`early_finish`).
- **Ends when *your voice* stops, even with music playing.** End of speech is decided by a voice activity
  detector ([Silero VAD](https://github.com/snakers4/silero-vad), bundled with faster-whisper), not loudness. On top of
  that, a frame only counts if it's clearly above the background measured just before you spoke. Music, TV and fans
  count as silence, and so do sung vocals, which sit at that background level. While it listens, the laptop's
  volume drops to 30% of its level and is then restored exactly (crash-safe; `duck_while_listening`). Two more safeguards: with voice match, a command
  ends after 2 s that aren't your voice, and a long command whose last 2 s contain no words ends there. "Hey Claude"
  said over ongoing music is still spotted.
- **Instant actions** with no model call (~0.2 s): open any Start-menu app, close common ones (Chrome, Edge,
  Spotify, Discord, Word, Excel, PowerPoint, Notepad, Calculator, Teams, Outlook, Steam, Zoom, Obsidian, TickTick,
  Settings; never Explorer), exact volume, media keys, maximize/minimize, sleep, "copy that" (its last reply to your
  clipboard), the time and date, plus any **script skills** you've taught it (see below).
- **Timers, alarms and a stopwatch** with sound effects. "Set a timer for 10 minutes for pasta", "wake me up
  at 7", "set an alarm for 6:45 every weekday", "start the stopwatch", "lap", "show my timers". When one goes
  off, the pill drops down as a ring card (the time, the label, Dismiss and Snooze / +1 min) without stealing
  your keyboard, and a soft chime loops (the volume is raised to at least 35% while it rings, then put back).
  Say "Hey Claude, stop" or "snooze", or click. The dropped pill lists running timers and the next alarm; the
  chat window has a timers panel (Timers / Alarms / Stopwatch) with presets, pause, +1 min, alarm switches,
  repeat and laps. Also: "start a focus timer" (pomodoro, 25 min), "how much time is left", "add 5 minutes to
  the timer". Snooze length, snooze on/off, ring volume and auto-quiet time are settings it can change by voice.
  Everything survives a restart. Nothing rings while the computer is asleep, and an alarm more than 30 minutes
  late is reported as missed instead of rung. `python clock.py "<phrase>"` and `python clock.py list` work from
  a terminal.
- **Tray icon and taskbar app.** Left-click the tray icon to open the chat; right-click for Open chat, New conversation,
  Timers & alarms, Restart and Shut down. Pin the "Hey Claude" app to the taskbar: it opens the chat, or starts
  Hey Claude first if it's shut down. Closing the chat hides it to the tray.
- **The right model *and effort* for the job.** Plain questions go to a **Fast** session (Sonnet, low effort, web
  search only, a lean prompt: first words in about 1-2 s). Short actions go to Haiku. Screen, tasks, calendar,
  anything that changes a Windows setting or Hey Claude itself (its memory, dictionary, settings, skills), and multi-step work (or more than 14 words) go to Sonnet at medium
  effort. Research, writing, coding and planning (or more than 30 words) go to Opus at high effort with
  sub-agents. Every session can search the web. Say "use Opus…" to choose. If Fast or Haiku says it can't do
  something, the request quietly moves up a model (Fast/Haiku → Sonnet → Opus). Each one is a long-running
  `claude -p` session, so there's no start-up delay (it starts fresh every 20 commands). Models per tier and effort
  per model are settings (`models`, `effort`).
- **Long tasks run as long as they need.** Nothing is cut off for time. A watchdog only looks in when a task has
  gone quiet for 11 minutes (or every 25 minutes of a long run): a Sonnet judge decides whether it's still
  working, needs a nudge (a hint is added to the task), or is truly stuck (only then is it stopped, and it offers
  to try again).
- **Knows what's going on.** Every request carries a one-line snapshot (time, power, running timers and alarms,
  what's open in Hey Claude, plan usage), so "add five minutes" or "turn that off" just work.
- **Says when you're offline.** With no internet it tells you within a couple of seconds, keeps the request, and
  runs it automatically when the connection is back.
- **Sees your screen when you mean it.** "this", "that page", "here" attach a screenshot of every monitor,
  taken the moment you spoke. The HUD is never in them.
- **Talks back.** [Kokoro](https://github.com/thewh1teagle/kokoro-onnx) TTS, sentence by sentence. It never
  clips the first word on Bluetooth speakers (see *How it works*). Say "Hey Claude" over it to interrupt.
- **Conversations.** Commands share context across models until 15 quiet minutes pass, or you press **New
  conversation**. A few seconds after each reply the mic stays open, so a follow-up needs no wake word.
  If it asked you a question, it waits for your answer. Short replies ("yeah", "no", "sure", "go for it",
  "proceed") always count there: they skip the noise filter's list of words Whisper invents ("yeah", "okay"),
  and voice match is lenient for a single word (too short to score reliably).
- **Memory.** `permanent.md` holds things you tell it to remember. `learned.md` is its own notes, reviewed
  automatically at the end of every conversation (by Sonnet or Opus, never Haiku), including after a restart.
- **Safety first.** Claude Code's auto permission mode checks every action. Destructive or outward-facing
  actions always get a confirmation question. **Sending email and installing software are behind a code-enforced
  approval lock** (`approval_gate.py`): Send (the Gmail send helper or a Ctrl+Enter keystroke), and install
  commands (winget, choco, scoop, `wsl --install`, msiexec, Add-AppxPackage, Install-Module, DISM features, pip,
  npm, yarn, pnpm…), are blocked unless you said or typed a clear "yes" to its question in the last 90 seconds.
  One yes allows one. Unusual phrasings ("go ahead and build it") are read by a small Haiku check; anything
  unclear counts as no. The exception is a bare `pip install <PyPI package> --target workspace\tools-libs`
  (isolated helper libraries, no pipes, chaining, index URLs or wheel/URL installs), which runs without asking.
  Commands that only *mention* an installer (an echo, a search, a file being written) are cleared by a quick Haiku
  check instead; if that check fails, the command is blocked.
  **It can change its own code, but only with your yes:** the lock blocks edits to the program folder until you
  approve (one yes opens a 15-minute window), it backs up the files first, and if the new code doesn't start
  within 150 s, `relaunch.py` restores the backup and starts the old version.

### The HUD and chat window

| You do | It does |
|---|---|
| Push the mouse against the **top-center edge** of the screen | A pill slides down. Move away and it slides back up. While the internet is down it says *Offline · N requests waiting*. It never covers a chat you can see, whether or not it's the active window. Its statuses show in the chat instead, and only a ringing alarm still shows its card. Setting `pill_edge_block`: `chat` / `fullscreen` / `both` / `off`. If the chat is completely covered by other windows, clicking the pill brings it forward. Dragging a window to the top edge doesn't drop it. |
| **Hover** the pill | It grows a little to show the latest messages |
| **Click** the pill, or **tap F20** | Opens the chat window (WebView2, in the pill's dark theme): the full conversation, formatted replies labeled with the exact model (*Opus 5.5*), a text box. It always slides down from the top center at its default size; resize or maximize it while it's open. |
| While it works | Each tool call shows as it happens, and the reply appears word by word as it's written |
| **⌄ Used N tools** under a reply | Every tool call it made, with results and line-by-line diffs for file edits (+N −M, unchanged lines folded; thinking too, when there is any) |
| **Chats** sidebar → **Continue this chat** | Picks an old conversation back up: new messages go on its end, and every model gets it as context |
| The **model picker** next to Send | Model (Auto / Haiku / Sonnet / Opus) and effort (Auto / low / medium / high / xhigh / max) for this conversation; back to Auto with a new one |
| The **usage meter** in the header | Your plan's 5-hour usage (weekly in the tooltip); amber from 80%, red from 95% |
| The **clock button** in the header | Opens the timers panel (Timers / Alarms / Stopwatch) |
| **+**, drag-and-drop or paste | Attaches files (copied to `workspace/uploads/`); it reads them |
| Click a **file path** in a reply | Opens it; right-click shows it in Explorer; hover previews images and text |
| Answer **cards** under a question | One click answers (the model adds them with `[choices: A \| B \| C]`) |
| Type and press **Enter** | Sends it (Shift+Enter for a new line, ↑ / ↓ to step through what you sent). Typed replies are shown as text (with formatting). Ask to hear it ("say it out loud", "read it to me") and it's spoken too. |
| **Hold F20**, or click the mic | Listens like you said "Hey Claude" (push-to-talk) |
| Say **"Hey Claude"** with the chat open | The text box becomes a listening panel, then your words and the reply land in the chat |
| **Stop** under "Working…" | Abandons the request. The model restarts fresh but keeps the conversation as context. |
| **New conversation** (or Ctrl+N) | Starts a new log. The old one is kept (open it from the chats sidebar), and memories and settings carry over. |
| ⋯ → theme, font, text size | Dark / Light / Match Windows, sans (Segoe UI, default) or serif replies; also settings (`chat_theme`, `chat_accent`, `chat_font`, `chat_font_size`) it can change by voice |
| ⋯ → **Learn my voice**, **Open conversation logs**, **Open settings file** | Voice match setup (see below), the `conversations` folder, `settings.json` |
| ⋯ → **Restart / Shut down Hey Claude** | Restarts or quits the program (not the computer). Click twice within 4 s to confirm; it stops anything in progress. After a shutdown it starts again at your next sign-in. |
| Drag the **pill** | Moves it anywhere. A click on the pill still opens the chat. |
| **X**, **Esc** or **F20** | Hides the chat (to the tray). Esc first closes an open menu, the timers panel or listening. |
| Click the **tray icon** or the pinned **Hey Claude** app | Opens the chat. The app also starts Hey Claude if it's shut down. |

Each reply has a copy button, and code blocks have their own. If the chat window can't start (no WebView2), the older built-in chat is used
instead (`"chat_window": "classic"` forces it).

When a reply leaves the mic open (a question, or the few seconds after each reply), it starts listening about
**1 second before the voice finishes** and shows it, so you can jump in at the end like in a real conversation
(`listen_early_seconds`; its own words picked up in that overlap are stripped).

### Script skills: teach it new instant commands

Say *"whenever I say 'flip a coin', answer heads or tails — make that a skill"* (or *"make that a skill"* right
after it did something useful). Claude writes a small script and a manifest into `workspace/skills/<name>/`, tests it
once, and from then on that command runs the script **directly, with no model call**. That's about as fast as the
built-in instant commands (a PowerShell skill takes ~0.3 s). The chat labels these replies **Skill · name**.

```json
{
  "name": "Screen brightness",
  "triggers": ["(?:set|change) (?:the )?brightness (?:to )?{n}(?: ?%| percent)?", "brightness {n}(?: ?%| percent)?"],
  "params": {"n": {"type": "int", "min": 0, "max": 100}},
  "script": "run.ps1",
  "args": ["{n}"],
  "reply": "[silent] Brightness {n}%.",
  "approval": false,
  "timeout": 10
}
```

**Spotify by name** ([`skills-examples/spotify-play-by-name`](skills-examples/spotify-play-by-name)): *"play Blank
Space by Taylor Swift"*, *"play my Study playlist"*, *"play the Pints With Aquinas podcast"*, *"play the album 1989"*,
*"play some Taylor Swift"*. It searches the Spotify Web API (your own playlists first) and starts the top result on the
device that's playing, otherwise on this laptop's Spotify app, which it opens if needed. Silent, with no screen clicking.
It needs Spotify Premium and a one-time setup:
1. Create a free app at [developer.spotify.com/dashboard](https://developer.spotify.com/dashboard), with redirect URI
   `http://127.0.0.1:8888/callback` and the Web API.
2. Run `run.py --setup <Client ID>`.
3. Run `run.py --login` (PKCE, no client secret).

The Client ID and the refresh token stay in local, git-ignored files.

Triggers are regular expressions matched against the whole command, and `{n}` captures a parameter (number words
like "seventy five" work too). `reply` can use `{output}` (what the script printed), or `[silent]` to just flash
"Done". See [`skills.py`](skills.py) for the full format.

**Skills that ship** ([`skills-examples/`](skills-examples), copied to `workspace/skills/` the first time Hey Claude
runs). Like every skill, each runs through the model once before it's trusted (see below).

| Skill | Say |
|---|---|
| Battery status | "what's my battery" |
| Screen brightness | "brightness 40" |
| Volume status | "what's the volume" (which device and its level) |
| Lock / hibernate | "lock my computer", "hibernate" |
| Caps Lock / Num Lock | "turn caps lock off", "turn on num lock" |
| Media keys | "next song", "previous track", "pause the music" |
| Weather | "what's the weather tomorrow" (put your city in `weather/config.json`, see `config.example.json`; otherwise wttr.in guesses it from your connection) |
| Timer until a time | "timer for 4" (counts down to the next 4:00, not 4 minutes) |
| Timer and alarm status | "what timers do I have", "when am I waking up tomorrow" |
| Open the timers panel | "show my timers" |
| Voice match on/off | "turn voice match off" |
| Maximize the chat | "maximize yourself" |
| Spotify app | "play spotify" (resumes only if paused), "what's playing", "search for lo-fi on spotify" |
| Spotify by name (Web API) | see below; "switch the music to my laptop" also needs this setup |
| Rickroll | "rickroll me" (ad-free Internet Archive copy) |

Skills can't get around the safety rules:

- **A new or changed skill is not trusted yet.** Its first run goes through the model's own tools, so Claude Code's
  permission checks see it. Only then does it run instantly. The trust list lives outside the workspace. To trust every current skill at once after reviewing them yourself, run
  `hey_claude.py --verify-skills` (it runs none of them; skills that need approval still ask every time). Hey Claude can run it too, on *"verify all skills"*, but only after a yes to a question naming the skills; the approval lock enforces that.
- **Anything destructive or outward-facing always asks first.** A static scan forces approval for scripts that
  delete, overwrite, kill, shut down, change settings or send. The model then asks the confirmation question and
  runs the script only after a clear yes.
- **No downloaded code, no installs.** Scripts that download-and-run code or install software are disabled.
- **Timeouts and sandboxed arguments.** Each run has a timeout (default 15 s, at most 60). Spoken values are passed as
  plain arguments, never through a shell. Scripts must be `.ps1` or `.py` inside their own folder, and triggers so
  broad they'd catch every command are rejected.
- If a skill fails, the request falls back to the normal model, along with the error, so it can do the job (and
  fix the script).

### Follow-ups while it's working

While Claude is still working on something, just keep going. Say *"Hey Claude, also…"* or type in the chat, and
your follow-up is added to the **running task**: Claude Code folds a message that arrives mid-task into the same
turn, so you get one answer that covers both. Instant commands and skills still run immediately in the meantime, and
*"stop"* or *"cancel"* ends the task. (Model calls run on a worker thread, so the mic and the chat never block.)

### Voice match

Say *"Hey Claude, learn my voice"* (or use the chat's ⋯ menu) and read 5 short phrases. From then on it only
wakes for **your** voice. Roommates saying "Hey Claude", or talking in the middle of your command, are ignored silently.
It uses a [WeSpeaker](https://github.com/wenet-e2e/wespeaker) ResNet34 speaker-embedding model, running locally with
onnxruntime (~35 ms per check). Only voiceprints are stored (lists of 256 numbers in `voiceprint.json`: your enrollment plus up to 30 recent
matches), never audio. It keeps
itself current from commands that matched confidently. With too little speech to judge, it falls back to the old
loudness/pitch check instead of dropping you, and F20 and the chat always work. *"Forget my voice"* turns it off.

### Heads-ups

On its own, the pill (never the voice) shows a heads-up for:
- **low battery**, at 20% and again at 10%
- **calendar events**, 10 minutes before they start
- **timed tasks**, an hour before they're due
- **all-day tasks due today**, in the morning, and those **due tomorrow**, in the evening

Low battery is checked locally. Calendar and TickTick are read once an hour by a small, read-only Sonnet session
(no built-in tools, JSON answers only), and only while the screen is on. Heads-ups wait for a quiet moment. They're configurable in `settings.json`: `heads_up`, `heads_up_check_minutes`,
`heads_up_battery_percent`.

**Notices from your own scripts:** any program on the PC can show a message on the pill by putting a small `.json` file
in the `notices` folder: `{"title": "...", "detail": "..."}`, plus optional `key` (a newer notice with the same key
replaces it) and `ttl` (seconds it stays worth showing). Write it under
another name and rename it to `.json`, so it's never read half-written. Hey Claude deletes the file when it takes it; if
it's still there after about 20 seconds, show the message another way. Settings: `script_notices`, `notice_seconds`.

**When one goes away:** a heads-up or notice stays as long as you aren't touching anything, so it's still there when you come
back. A click outside it closes it; otherwise it goes after `notice_seconds` (6) of you using the PC. Hover over it to keep
it (the time starts over when you leave) and to get two buttons: copy its text, and an × that closes it right away.

**Notifications panel:** the bell in the chat window (or *"show my notifications"*) lists everything the pill showed, plus
what came in while the screen was locked, grouped by day, with search, copy, remove and Clear all. A dot means something new. It's
kept for `notice_history_days` (30) in `notices-log.jsonl`, on this computer only.

**Muted-audio card** (`mute_watch.py`): when an app starts playing sound (for at least 1.5 seconds) while the laptop
is muted or at 0%, the pill drops a "Device is muted" card naming the app, with **Unmute** and **Dismiss** buttons
(clicking the card also unmutes). It goes away by itself after 20 s, and comes back only after 20 s of quiet or
after you unmute and mute again. While the chat is open, it's a note in the chat instead. It watches every audio
session's peak meter through Core Audio, which still moves while the output is muted, ignores Hey Claude's own
sounds, and only runs while the screen is on and unlocked. Turn it off with `mute_alert: false`.

### Undo

*"Undo that"* reverses the last action. Volume, media keys, window size and opening/closing apps are reversed
instantly. So are skills that ship an undo: their script prints `UNDO: <value>`, which is handed to the skill's undo
script. Anything Claude did goes back to Claude with a note on what to reverse. The approval rules don't change: if
undoing means deleting, closing something with unsaved work or sending, it asks first. Sent messages can't be unsent.

### Checking its own work

After a task that changed something (a file edit, any PowerShell or Bash command, a connector action such as a task
or calendar change), the reply goes out right away, then a separate Sonnet session (low effort) takes a quick
read-only look at the real state in the background to see whether it really worked. If it did, nothing is said. If
it didn't, it fixes it and says so in a reply headed **Checked after the task** (amber edge in the chat), once
nothing else is going on. Questions, read-only work and replies that ask you something aren't checked. Turn it off
with `"verify_tasks": false`.

Also in the voice: links are said as the site and page name, and file paths as the file name, while the chat shows
them in full. The end of its own sentence that the mic picks up when you answer quickly is stripped, even if misheard.

### Personal voice dictionary

Speech recognition knows common English, not *your* words. `vocab.py` builds a private dictionary
(`workspace/vocab.json`) from what's on your computer and in Hey Claude's own data:

- your `speech_words`, memory files and past conversations (what *you* say counts most, recent most)
- skill names, your Spotify playlists and podcasts, Start-menu apps, folder names in Documents and Desktop
- your git name and email, your GitHub handle, and the code projects in your usual folders (file names, functions)

Whisper's own tokenizer decides what's worth teaching: a word it needs several pieces for is one it would likely get
wrong. Acronyms, CamelCase, model numbers, emails, domains, file names and snake_case always count. Then it's used
two ways:

1. **Priming.** Whisper's prompt (about 220 tokens) gets the command words, then your `speech_words` (always, first),
   then the most useful personal words for right now: what the conversation is about, what you say often, and in a
   **coding context** (a code editor or terminal in front, or a conversation about code) file names and identifiers.
2. **Correction**, after recognition:
   - known mishearings, from `workspace/memory/speech.md` (`- "Priya Rumen" = Priya Raman`)
   - words split apart ("tick tick" → TickTick) or glued together ("OpenDesmos" → Open Desmos)
   - spelled acronyms ("a s u" → ASU) and near misses on unusual names ("Bamboo Lab" → Bambu Lab)
   - emails and sites said aloud ("... at gmail dot com", "github dot com")
   - in a coding context, spoken code: "hey claude dot py" → `hey_claude.py`, "approvalgate.py" →
     `approval_gate.py`, "dash dash amend" → `--amend`, "snake case build prompt" → `build_prompt`,
     "open paren x close paren" → `(x)`, "underscore". Turn this part off with `code_dictation`.

Ordinary words are left alone, and "Hey Claude" is never rewritten. On a test of 381 real past messages, it
changed only the 19 that held a misheard or split-up word. Spoken test phrases full of personal words went from
12/21 right to 21/21 on the GPU model (14/21 to 21/21 on the CPU), with no slower recognition.

**It keeps itself current.** It's rebuilt at startup, every 6 hours, and after each conversation's wrap-up review.
That review also writes down anything that was misheard in `memory/speech.md`, so the fix is there next time.
**Settings win:** `speech_words` are always primed first, `speech_fixes` (whole-command fixes) run before
anything else and are never overridden, and `personal_vocab: false` turns the dictionary off.
`python vocab.py show | prompt [code] | correct "text" [code] | build` shows what it's doing.

### Session memory

When a conversation ends, the same review that updates learned memory also adds a line to
`workspace/memory/sessions.md`: what you were working on and what's still unfinished. That file is loaded into every
new conversation, so *"what was I working on?"* or *"where did we leave off?"* just works, even days later.

### On battery

The always-on wake word only runs while plugged in or docked, to save power. Everything else still works on
battery: the HUD, the chat, typing, and **holding F20 to talk**. The mic opens just for that command and its
reply, then closes again.

To get the same behavior while charging (on a power bank, say), create an empty file named `battery-mode.flag`
next to `hey_claude.py`. Hey Claude then acts as if it's unplugged, with speech on the CPU so the NVIDIA GPU can
sleep. Delete the file to go back.

---

## Requirements

- Windows 10/11 (uses Win32 APIs directly). The chat window needs the WebView2 Runtime, which is built into
  Windows 11 and usually present on 10; without it the classic chat is used.
- Python 3.11
- [Claude Code](https://docs.claude.com/en/docs/claude-code) installed with the native installer
  (`%USERPROFILE%\.local\bin\claude.exe`) and signed in
- A microphone. An F20 key is optional (many mice and macro pads can send it).

## Install

Or let Claude Code do it: copy [`installer-skill/install-hey-claude`](installer-skill/install-hey-claude) into
`%USERPROFILE%\.claude\skills\` and ask Claude to install Hey Claude. It asks before every download.

```powershell
git clone https://github.com/shawnm07/Hey-Claude.git
cd Hey-Claude
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**Speech models** (download once into `models\`, about 600 MB):

```powershell
.\.venv\Scripts\python.exe -c "from faster_whisper import WhisperModel as W; [W(m, device='cpu', compute_type='int8', download_root='models') for m in ('small.en','tiny.en')]"
```

**Optional, NVIDIA GPU** (much faster, more accurate recognition while plugged in; about 2 GB of CUDA
libraries on disk plus a 1.6 GB model). Without these it simply stays on the CPU:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-gpu.txt
.\.venv\Scripts\python.exe -c "from faster_whisper.utils import download_model as d; d('large-v3-turbo', cache_dir='models')"
```

**Voice:** download `kokoro-v1.0.int8.onnx` and `voices-v1.0.bin` from the
[kokoro-onnx releases](https://github.com/thewh1teagle/kokoro-onnx/releases) (model files v1.0) into `voice\`.

**Voice match (optional):** download `voxceleb_resnet34_LM.onnx` (26.5 MB) from
[Wespeaker/wespeaker-voxceleb-resnet34-LM](https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34-LM) into
`voice\speaker\`. Without it, everything else works and voice match is simply unavailable.

**Try it:**

```powershell
.\.venv\Scripts\python.exe hey_claude.py --say "Hello, I'm Claude."   # test the voice
.\.venv\Scripts\python.exe hey_claude.py --debug                      # run with a console, logging every phrase
```

More test flags: `--transcribe <file.wav>` (prints the transcript, whether it heard the wake word, and the route),
`--screens` (tests capturing every monitor), `--demo` (walks the pill through its states).

**Start it at sign-in** (no console window):

```powershell
$dir = (Get-Location).Path
$action = New-ScheduledTaskAction -Execute "$dir\.venv\Scripts\pythonw.exe" -Argument "`"$dir\hey_claude.py`"" -WorkingDirectory $dir
Register-ScheduledTask -TaskName "Hey Claude" -Action $action -Trigger (New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME)
```

**Taskbar app (optional):** build the small launcher and add it to the Start menu, then right-click
**Hey Claude** in the Start menu → **Pin to taskbar** (Windows doesn't let programs pin themselves):

```powershell
powershell -ExecutionPolicy Bypass -File launcher\build.ps1
```

## Make it yours

On first run Hey Claude creates its private workspace files, which are git-ignored and never leave your computer:

| File | What it is |
|---|---|
| `workspace/CLAUDE.md` | Instructions for the assistant, created from `CLAUDE.example.md`. Add your task app, lists, school or work context, and helper scripts here. |
| `workspace/instructions.md` | Tone and habits ("be more concise"), created from `instructions.example.md`. It can change this itself when you ask. |
| `workspace/memory/` | `permanent.md` (what you told it to remember), `learned.md` (its own notes), `about-user.md` (your profile), `sessions.md` (what you've been working on), `speech.md` (words speech recognition gets wrong) |
| `workspace/vocab.json` | The personal voice dictionary, rebuilt automatically (`vocab.py`) |
| `workspace/settings.json` | Models per tier, effort, voice, timings, `chat_hud`. It can edit this by voice ("use Sonnet for simple stuff"). |
| `workspace/conversations/` | One JSON-lines log per conversation, append-only |
| `workspace/skills/` | Your script skills (starts with the samples) |
| `workspace/tools-libs/` | Python helper libraries it installs for itself (`pip --target`, no yes needed) |

It may change its settings, instructions and memory by voice. It edits its own code only after you say yes
to the exact change: it backs up first, restarts itself, and rolls back automatically if it doesn't start.

### Settings

`workspace/settings.json` is re-read live (except where noted), and bad values are ignored. Ask by voice
("use Sonnet for simple stuff", "make the snooze 10 minutes") or edit the file (⋯ → **Open settings file**).

| Setting | Default | Values | What it does |
|---|---|---|---|
| `models` | quick: sonnet, simple: haiku, normal: sonnet, complex: opus | haiku / sonnet / opus | Model per tier |
| `effort` | quick: low, haiku: low, sonnet: medium, opus: high | low / medium / high / xhigh / max | Effort per model |
| `fast_answers` | true | true / false | Plain questions go to the fast session |
| `wake_sensitivity` | high | normal / high / max | How far away and over how much noise it hears "Hey Claude" |
| `early_finish` | true | true / false | Run a complete instant command 0.4 s after you stop |
| `pause_allowed_seconds` | 1.4 | 0.8 – 4 | How long you can pause mid-command |
| `answer_window_seconds` | 8 | 3 – 30 | How long it waits for your answer to its question |
| `listen_after_reply_seconds` | 3 | 0 – 10 | Mic stays open this long after a reply (follow-ups without the wake word) |
| `listen_early_seconds` | 1.0 | 0 – 3 | Start listening this long before the voice finishes |
| `voice` / `voice_speed` | af_heart / 1.1 | Kokoro voice name / 0.7 – 1.6 | The voice |
| `hud_seconds_after_reply` | 10 | 3 – 120 | How long the pill stays down after a reply |
| `pill_edge_block` | chat | chat / fullscreen / both / off | When the top edge does not drop the pill |
| `pill_timer_chips` | true | true / false | The dropped pill lists timers, alarms and the stopwatch |
| `snooze_minutes` / `snooze_enabled` | 5 / true | 1 – 60 / true / false | Snooze |
| `ring_min_volume` | 35 | 0 – 100 (0 = leave it) | Lowest volume while something rings |
| `ring_quiet_after_minutes` | 5 | 1 – 60 | A ringing alarm goes quiet after this (the card stays) |
| `verify_tasks` | true | true / false | Background check after tasks that changed something |
| `voice_match` / `voice_match_threshold` | true / 0.4 | true / false / 0.2 – 0.8 | Only wake for your voice (once learned); higher is stricter |
| `heads_up` | true | true / false | Pill heads-ups |
| `heads_up_check_minutes` | 60 | 15 – 720 | How often the calendar and tasks are checked |
| `heads_up_battery_percent` | 20 | 5 – 50 | Low-battery heads-up level |
| `script_notices` / `notice_seconds` | true / 6 | true / false / 2 – 60 | Other programs' notices on the pill, and how long heads-ups and notices stay once you're using the PC |
| `notice_history_days` | 30 | 1 – 365 | How long the Notifications panel keeps them |
| `mute_alert` | true | true / false | "Device is muted" card |
| `sleep_after_lock_minutes` | 10 | 0 – 120 | Once the laptop is really locked and has been quiet this long (no input, nothing working), it sleeps; it never hibernates by itself (0 = never sleep). While unlocked it never sleeps |
| `stay_awake_after_auto_lock` | true | true / false | When Windows locked the laptop by itself (the screen saver ran past its sign-in limit), it stays on until you sign in; only a lock you make starts the sleep countdown |
| `sleep_ignore_programs` | Stream Deck, Wispr Flow, Legion Toolkit | program names | Their constant background activity doesn't count as "something is working" |
| `duck_while_listening` | true | true / false | Turn the volume down while it listens |
| `speech_device` | auto | auto / gpu / cpu | auto: GPU when plugged in, CPU on battery |
| `speech_words` | [] | up to 60 words, e.g. `["Priya", "Kalamazoo", "Obsidian"]` | Names and words recognition should expect |
| `speech_fixes` | {} | e.g. `{"knotes": "notes"}` | Whole-command corrections (added to built-ins like "log" → "lock") |
| `personal_vocab` | true | true / false | The automatic personal voice dictionary (priming and corrections) |
| `code_dictation` | true | true / false | In a coding context, spoken code becomes code ("dot py", "underscore", "open paren") |
| `chat_hud` | true | true / false | false = plain status pill, no chat window (at startup) |
| `chat_window` | web | web / classic | The chat window or the older Tk chat (at startup) |
| `chat_theme` | dark | dark / light / system | Chat theme |
| `chat_accent` | #d97757 | #rrggbb | Accent color |
| `chat_font` / `chat_font_size` | sans / 15 | sans / serif / 11 – 22 | Reply font |

Set `"chat_hud": false` in `settings.json` (then restart) to go back to the plain status pill with no chat window.

## How it works

```
mic ─► energy gate ─► tiny.en: "Hey Claude"? ─► Whisper transcribes ──► false-wake filter
                                                                            │
     typed in the chat / F20 hold ─────────────────────────────────────────┤
                                                                            ▼
                         instant local action ◄── router ──► warm Claude Code session
                                                              (Haiku / Sonnet / Opus,
                                                               stream-json over stdin)
                                                                            │
          HUD: pill (Tk) + chat (WebView2) ◄── reply ──► Kokoro TTS ─► speaker
```

A few details that took some figuring out:

- **No clipped first words on Bluetooth speakers.** Many speakers mute their amplifier on pure digital silence
  and take about half a second to wake. So "silence" is an inaudible 20 Hz tone at -40 dBFS, and the speaker is
  woken the moment you say "Hey Claude", while Claude is still thinking.
- **No choppy voice.** Task Scheduler starts programs at below-normal priority. Hey Claude raises itself to
  normal and runs playback on an MMCSS "Pro Audio" thread with a 0.4 s buffer.
- **The HUD never steals focus** (`WS_EX_NOACTIVATE`) until you open the chat. Closing the chat gives focus
  back to the window you were in. F20 uses `RegisterHotKey` plus key-state polling for hold detection, not a
  global keyboard hook, so typing elsewhere is never slowed down.
- **Screenshots never include the HUD.** The pill and chat window are permanently excluded from screen capture
  with `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)`. That covers the screen context sent with a command, the
  separate `--screens` process the model runs, and other capture tools. They stay fully visible on your monitor.

### Files

| File | |
|---|---|
| `hey_claude.py` | Listener, wake word, routing, Claude sessions, voice, local actions |
| `hud.py` | The status pill (and the classic Tk chat); bridges the pill, tray and F20 to the chat window |
| `webchat.py` | Starts the chat window process and talks to it (local socket with a random key); restarts it if it dies |
| `chat_window.py` | The chat window process (pywebview + WebView2): native frame, slide-down open / slide-up close, hidden from capture, files, uploads |
| `chatui/` | The chat's HTML, CSS and JavaScript (own markdown renderer, no CDN, works offline) |
| `chatlog.py` | Append-only conversation logs |
| `skills.py` | Script skills: manifests, trigger matching, safety scan, runner, undo |
| `vocab.py` | The personal voice dictionary: harvesting, ranking, context-aware priming, corrections, spoken code |
| `voiceid.py` | Voice match: Kaldi-style filterbank + WeSpeaker embeddings, enrollment, adaptation |
| `headsup.py` | Proactive heads-ups: battery, calendar events, due tasks |
| `shapes.py` | Smooth dot, icons and buttons for the pill |
| `notices.py`, `chatui/notices.js` | The notification history and its panel in the chat window |
| `mute_watch.py` | "Device is muted" card with Unmute when sound plays while muted |
| `activity.py` | Is it really locked, and is anything still working (processor, disk, network, graphics, Claude sessions)? |
| `audioduck.py` | Turns the laptop's volume down while listening, restores it exactly (crash-safe) |
| `skills-examples/` | Sample skills, copied to `workspace/skills/` on first run |
| `relaunch.py` | Starts Hey Claude again after *Restart Hey Claude*; rolls back a self-edit that doesn't start |
| `tray.py` | The notification-area icon and its menu |
| `clock.py` | Timers, alarms and stopwatch: state, voice phrases, synthesized sounds, a command line |
| `clock_engine.py` | Decides when timers and alarms ring, plays the chime, keeps the volume audible; the pill shows its ring card |
| `chatui/clock.js` | The timers / alarms / stopwatch panel inside the chat window |
| `launcher/` | `HeyClaude.exe` source (C#), its icon, and `build.ps1` (compiles it, adds the Start-menu shortcut) |
| `approval_gate.py` | Claude Code `PreToolUse` hook that enforces the approval lock (email Send, installs, trusting skills, self-edits) |
| `tools/` | Gmail compose / send helpers (browser only; no email API access) |
| `workspace/CLAUDE.example.md` | Template for the assistant's instructions |
| `workspace/instructions.example.md` | Template for the tone and habits file |
| `installer-skill/` | A Claude Code skill that installs Hey Claude (`install-hey-claude/SKILL.md`), plus its listing images |
| `docs/` | README screenshots |
| `requirements.txt`, `requirements-gpu.txt` | Python packages; the GPU file adds the CUDA libraries (cuBLAS, cuDNN) |
| `CLAUDE.example.md` | Rules for developing this repo with Claude Code. Copy it to `CLAUDE.md` (git-ignored), which Claude Code loads. |

Created at run time and git-ignored: `models/`, `voice/` (downloads), `backups/` (self-edit backups), `sounds/`, `notices/`,
and the working folders of its helper sessions (`quick/`, `triage/`, `headsup/`, `watchdog/`).

## Privacy

- Audio is never saved or uploaded. Only the text after the wake word (or what you type) goes to Claude, plus
  screenshots when your command refers to the screen.
- Conversations, memory, settings and screenshots stay in `workspace/` on your machine and are git-ignored.
- Connectors that could send messages on your behalf (Gmail, Slack and similar) are blocked for its Claude sessions.

## Troubleshooting

- Everything is logged to `hey-claude.log` next to the script.
- "Claude Code isn't signed in": run `claude` once in a terminal and sign in.
- No pill when you push the mouse to the top edge: it only triggers in the middle of the **primary** screen's
  top edge, with no mouse button held.
- F20 does nothing: another app may already own F20. Check the log for "F20 hotkey unavailable".

## License

[MIT](LICENSE): use it, change it, share it. Just keep the copyright notice.
