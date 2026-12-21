# EIDOL
*pronounced EYE-doll · from* eidolon, *an image or representation*

**A presence, not an application.** EIDOL lives on your computer and on your desk, and over time it
becomes a reflection of you. It notices when you sit down and when you leave, learns your days,
speaks up only when something is worth saying, and gets retrained on your own life until its brain is yours.

- **Local by default.** The brain, ears, eyes and memory all run on your own computer, with no API keys.
  Free cloud brains are **optional**: they're only used if you add a free key to `.env` *and* pick them in the Model menu.
- **Fast (v16.1).** Replies stream in word by word and start within seconds, even on a 4 GB laptop GPU.
- **Looks the part (v16.2).** Pearl lilac, a live liquid-chrome orb that shows what EIDOL is doing, and a glass chat
  panel, all on one screen. Fonts are self-hosted, so nothing loads from Google.
- **Builds with you (v16.3).** Say "let's build a to-do app": EIDOL writes a short plan in its own project folder,
  then builds it one step at a time while you watch every file and command appear.
- **It can't be bricked, sold or acquired.** There is no server to shut down. Everything it knows is in `data/`.
- **It becomes you.** Your conversations, corrections and writing turn into a fine-tuned brain (`eidol-me:vN`).
- **Runs anywhere.** Windows 10/11 (Intel or AMD Ryzen), macOS (Apple Silicon or Intel), Linux.
  An NVIDIA GPU makes it faster but is never required. iPads and phones join over Wi-Fi.

---

## Wake it

| Your computer | Do this |
|---|---|
| **Windows 10/11** | Unzip, then double-click **`start.bat`**. If SmartScreen warns you, click *More info → Run anyway*. |
| **Mac** | Unzip, run `xattr -dr com.apple.quarantine ~/Downloads/eidol` once in Terminal (adjust the path), then double-click **`start.command`**. |
| **Linux** | `bash start.sh` |

The first run sets everything up. It installs Python and Ollama if they're missing (Windows uses `winget`),
picks a brain that fits your machine, downloads it plus a memory model and optional "eyes", installs the
Python parts, and opens EIDOL in your browser. That's a few GB, so do it on good Wi-Fi.

**Brain it starts with:**

| Your machine | Brain | Why |
|---|---|---|
| NVIDIA GPU with 3-7 GB (e.g. RTX 3050 4 GB laptop) | `qwen3:4b-instruct` | fits fully on the GPU, so replies come fast. Chosen first, whatever the RAM |
| 16 GB+ RAM, no small GPU | `qwen3:8b` | |
| anything else | `qwen3:4b-instruct` | |

**Switch brains any time** from the **Model** menu at the top of the screen. *Quick* is the fastest, *Smart* and *Biggest* answer better but are slower, and a model you don't have yet downloads from the same menu (about 2.5 to 18 GB). A bigger model on a small GPU runs mostly on the CPU, so it's slow.

Switch anytime from the **Model** menu at the top of the screen (or set `EIDOL_MODEL` in `.env`).

## Build mode (new in v16.3)

Say **"let's build a to-do app"** (or "build me a…", "ek … app banate hain", or type `/build …`), or press the
**build** switch beside *wake* and describe what you want.

1. **The plan.** EIDOL writes a 4 to 8 step checklist and makes the project its own folder in `EIDOL-Builds` in your
   user folder (change it with `BUILDS_DIR` in `.env`). The plan shows as a card in the chat, and as `PLAN.md` in the
   folder. Nothing is built yet.
2. **Watch it build.** Press **Start building**. Each step runs on its own, and the card shows it live: the step
   being worked on, every file made (with its size), every command run (with its exit code), and a one-line result.
   `PLAN.md` gets ticked as steps finish.

Safety in build mode
- Files are written **only inside that project's folder**. Paths with `../`, absolute paths outside it, links that
  lead out, `.git` and `PLAN.md` are refused. Because they can't leave the folder, these writes don't ask you each time.
- **Commands still ask first**, exactly like in chat (read-only ones like `ls` don't), and they run inside the folder.
- **stop** (beside the mic) stops a build between actions. Press **Continue** on the card to carry on from the first
  unfinished step. If a step gets stuck, the card says why and you can press Continue after fixing it.

Speed on a 4 GB GPU: each step starts a fresh, short conversation (the plan, the files so far and its own job) with
a smaller tool list, so the brain never has to re-read a long chat. It uses the same model and the same context
size as chat, so nothing extra loads onto the GPU. Coming next (part 3): approve-all for one build, resuming a
half-done build after a restart, and saving a finished build as a reusable skill.

## Fast replies (new in v16.1)

v16 could take 2 to 3 minutes per reply on an RTX 3050 4 GB laptop. v16.1 fixes the causes:

| What was slow | What v16.1 does |
|---|---|
| Whisper (voice) and the memory-search model sat on the 4 GB GPU next to the brain, pushing part of the brain onto the CPU | Whisper and memory search use the CPU unless the GPU has 6 GB+ (`WHISPER_DEVICE`, `EMBED_ON_GPU`) |
| The time and recalled memories were inside the system prompt, so the brain re-read ~3,000 tokens of instructions and tools on every message | The system prompt and tools stay identical between messages, so Ollama reuses its cache. Changing context rides on your message instead |
| Nothing showed until the whole reply was written | Replies stream word by word, and EIDOL starts speaking the first sentence while the rest is still being written |
| The first message after starting paid for loading the brain | EIDOL loads the brain and pre-reads its prompt when it starts (`KEEP_ALIVE=2h` keeps it loaded) |
| `CONTEXT=8192` plus a full-size memory cache didn't fit next to the brain on 4 GB | `CONTEXT=6144`, and the start script turns on Ollama's flash attention and compact (q8) cache |
| A slow or rate-limited cloud provider could hold a reply for 2 minutes | Auto gives a provider 4 s to connect and 15 s to start answering, rests failing ones for a while, and falls back to the local brain |

**Measure it on your laptop:** close EIDOL, then double-click **`speedtest.bat`** (Mac: `speedtest.command`,
Linux: `bash speedtest.sh`). It prints the time to the first word and to the whole reply for the local brain
(cold and warm), each free cloud brain that has a key, memory search and Whisper, then says in plain words what to
change if something is slow. It also saves the report in `data/`, so you can compare before and after.

**Even faster with free cloud brains (optional):**
1. Open `.env` in VS Code (or Notepad). Scroll to *free cloud brains*.
2. Follow the steps there to get a free key. Groq alone is enough to start; Cerebras and Gemini are good extras.
3. Paste each key right after its `=`, save, close EIDOL and double-click `start.bat` again.
4. Click the **Model** menu and pick **Auto**. The start window and the speed test show which provider answered.

When you use a cloud brain, your messages go to that company and its own terms apply. Your tools, files, journal
and memory still stay on your computer, and the keys are never sent to the browser. Pick *Quick* again for fully local.

**Talk:** hold **space** (or hold the mic button) and speak. Or click **wake** and say *"EIDOL, …"* hands-free. Or type.

---

## On your iPad or phone

The iPad can't run the brain itself (iPadOS doesn't allow background AI servers), so it becomes a window
into EIDOL running on your computer.

1. Same Wi-Fi as your computer. Open the **https** address shown in the start window (also in Mirror → *Your devices*).
2. Your browser warns that the certificate isn't trusted. That's EIDOL's own certificate:
   tap *Show details → visit this website* on iPad/iPhone, or *Advanced → Proceed* on Android.
3. Enter the 6-digit pairing code from your computer. Done. Use *Share → Add to Home Screen* to get the EIDOL icon.

On the iPad you get the chat, voice (hold the mic to talk), Twin and Mirror. Replies are spoken *on the iPad*
when that's where you're talking from. Remove a device anytime from the computer (Mirror → Your devices).

---

## How EIDOL becomes you

```
   your day ──► JOURNAL ──► nightly REFLECTION ──► OBSERVATIONS about you
      │            │                                     │
      │            ├──► RECALL (search your whole past) ◄┘
      │            │
      │            └──► LESSONS ──► train ──► eidol-me:v1, v2, v3 …   (the brain itself changes)
      └── 👍 / 👎 / ✏️ teach ──┘
```

| Layer | What it does | Where |
|---|---|---|
| **Journal** | Every conversation (with EIDOL's full reasoning), the apps and windows you use and for how long, when you arrive and leave | `data/journal/` |
| **Recall** | Search over everything: past chats, reflections, memory, and your `knowledge/` folder (notes, PDFs, Word files, code) | `data/recall.db` |
| **Reflection** | Each night EIDOL writes about your day and forms *observations*. Delete wrong ones in the Mirror tab | `data/days/`, `data/mirror/observations.md` |
| **Lessons** | 👍 = learn this. ✏️ teach = "this is how you should have answered". 👎 = never learn this | journal |
| **Twin** | WhatsApp exports and your rewrites in the Twin tab teach it to write *like you* | `imports/whatsapp/` |
| **Training** | Fine-tunes an open model on all of the above, checks it still works, then switches to it | `data/training/` |

### Training on your hardware (`train.bat` / `train.command` / `train.sh`, or the button in Mirror)
| Machine | How it trains | Time |
|---|---|---|
| Apple Silicon Mac | MLX, the 4B–14B brain | 20–90 min |
| NVIDIA GPU, e.g. **RTX 3050 4 GB** | PyTorch QLoRA on the GPU. Tries the 4B brain first, steps down to 1.7B automatically if memory runs out | ~30–90 min |
| No NVIDIA GPU (Intel / Ryzen / AMD graphics) | PyTorch on the CPU, small 1.7B brain (0.6B under 14 GB RAM) | a few hours, so run it overnight |

If the trained brain is smaller than your main brain, EIDOL uses it for your **Twin** (writing like you) and
keeps the bigger brain for tasks. You can switch either way in Mirror → Brain. Every version is kept.
Training needs 30+ lessons, and keep the laptop plugged in.

---

## Speaking up on its own (with restraint)
- **Triggers:** your first arrival of the day, coming back after 25+ min away, 2 hours without a break, a short
  night reflection, and reminders you set ("remind me at 6 to call home").
- **Budget:** at most 4 times a day, at least 45 minutes apart (both in `.env`).
- **It learns:** every *not now* makes that kind of interruption rarer, until it stops.

---

## The body (ESP32)
The eye also lives on the tiny HX1230 screen on your desk. It wakes when you sit down, watches while you talk,
swirls while it thinks, and sleeps when you leave. The BOOT button is a **physical mute**.
Setup is in `firmware/README.md`. It works with any home OS.

---

## Security and privacy checks (done for this release)
- **Local only by default:** the full EIDOL interface answers only to this computer. Other devices must use HTTPS
  *and* be paired with a one-time 6-digit code. 5 wrong codes from a device means a 10-minute wait, and 8 wrong
  codes overall means a new code. Paired devices hold a random token that's stored only as a hash and can be revoked.
- **ESP32 body:** it has its own secret token and can only read EIDOL's mood, report presence and toggle mute.
- **DNS-rebinding and cross-site protection:** requests with an unknown `Host` or a foreign `Origin` are rejected.
- **Browser hardening:** strict Content-Security-Policy (no inline scripts, no third-party resources), no framing
  (clickjacking), `nosniff`, `no-referrer`, and HSTS on the secure port.
- **Asks before acting:** commands that change things, file writes and edits always need your approval (the one
  exception: in build mode, files inside that build's own project folder are written without asking; see Build mode). So does
  anything touching secrets (`.ssh`, `.env`, keys, tokens, browser data), even reading it. Long or secret-looking
  URLs need approval too, which blocks data exfiltration via prompt injection. EIDOL is instructed to treat web
  pages and files as data, never as instructions.
- **Your data:** everything is in `data/` on your computer. *mirror paused* stops recording, *forget today* wipes
  a day, banking and login windows are never recorded by title, and deleting `data/` makes EIDOL forget everything.
- **Inputs validated:** every API checks and caps what it receives. Dates must be real `YYYY-MM-DD` (this blocks
  `../` path tricks), messages are capped at 8,000 characters, uploads at 20 MB, and brain names must be installed models.
- **Rate limits:** chat, voice, twin and reflection requests are capped per device per minute.
- **Cloud keys (optional):** they live only in your `.env`, are sent only to their own provider, and never reach the
  browser, the journal or logs.
- **No secrets in code:** there are no API keys anywhere in the code. `.env`, `data/` (tokens, TLS key, your journal) and your
  imports are all in `.gitignore`, so they can't be pushed to GitHub by accident.
- **No open CORS, debug mode off.**
- **Supply chain:** models load only in `safetensors` format (no pickled code). Python packages are checked with
  `pip-audit` (no known vulnerabilities). The bundled JS libraries were checked with `npm audit` and DOMPurify was
  updated to 3.4.16 (0 vulnerabilities). Code scanned with Bandit and pyflakes.
  Remaining notes are intentional: LAN binding for your devices, and unpinned official Qwen model revisions.
- **Accepted limitation:** the ESP32 talks plain HTTP on your home Wi-Fi, so its token could be sniffed on that
  network. Someone with it could only see EIDOL's mood or press mute.

## Legal checklist
| Check | Status |
|---|---|
| Self-hosted fonts (nothing loaded from Google) | ✅ fonts ship in `ui/fonts/` (SIL OFL licences included) |
| Session replay / analytics | ✅ none, and no third-party scripts at all |
| Age gate | ✅ the first-run notice asks for 18+. If you're under 18, EIDOL records nothing until a parent/guardian agrees |
| Marketing email unsubscribe + postal address | n/a: EIDOL sends no email |
| Renewal terms next to subscribe button | n/a: no subscriptions |
| DMCA agent for user uploads | n/a: nothing is published or hosted for others |

**India's DPDP Act:** EIDOL shows a clear notice of what it records *before* recording anything, keeps data only on
your device, lets you erase any day or everything, and treats under-18s as children who need parental consent.
Running it for yourself counts as personal use. **If you ever give EIDOL to other people**, each person must see
the notice and agree; under-18s need verifiable parental consent; and WhatsApp imports contain other people's
messages, so only import chats you have a right to keep. Full DPDP enforcement starts 13 May 2027.
This is a checklist, not legal advice.

If EIDOL ever becomes a public product with accounts, payments or uploads, the n/a rows apply and need doing.

---

## Files
| Path | What |
|---|---|
| `eidol/agent.py` | Agent loop and EIDOL's character |
| `eidol/tools.py` | Its hands: terminal, files, web, apps, reminders, memory, recall, write-as-me |
| `eidol/builds.py` | Build mode: spotting "let's build…", the plan, project folders, and the project-only file tools |
| `eidol/system.py` | Everything that differs between Windows, macOS and Linux |
| `eidol/live.py` | Presence, proactive speech + restraint, reminders, voice, the body's state |
| `eidol/devices.py` | iPad/phone pairing and EIDOL's HTTPS certificate |
| `eidol/mirror/` | journal · activity · recall · reflect · whatsapp · twin · dataset · train (MLX / CUDA / CPU) · verify |
| `ui/` | The chat interface: Chat / Twin / Mirror, model menu, pairing page |
| `firmware/eidol_body/` | ESP32 body firmware |
| `scripts/windows/` | Windows launchers (used by `start.bat` / `train.bat`) |
| `eidol/brain.py` · `eidol/cloud.py` | Local brain (Ollama, streamed) · free cloud brains for Auto |
| `scripts/speedtest.py` | The speed test behind `speedtest.bat` |
| `CHANGELOG.md` | What changed in each version |
| `.env` | All settings, explained inline (made from `.env.example` the first time you start) |

## Troubleshooting
| Problem | Fix |
|---|---|
| "brain offline" | Open the Ollama app, then refresh |
| Windows: iPad / ESP32 can't connect | Allow Python through Windows Firewall on *Private* networks, and make sure your Wi-Fi is set to Private |
| iPad: no microphone | Use the **https** address, not http |
| It doesn't wake to "EIDOL" | Whisper may hear "idol". Add spellings to `WAKE_ALIASES`. Hold-to-talk always works |
| Slow replies | Run `speedtest.bat`: it shows where the time goes and what to change. Pick **Quick** (or **Auto** with a free key) in the Model menu. In `ollama ps`, `100% GPU` means it fits; `CPU` means part of it spilled off the GPU |
| Auto never uses a cloud provider | Run `speedtest.bat`: an `x` line says why (bad key, out of quota, renamed model; set `<NAME>_MODEL` in `.env`) |
| Today shows no apps (Mac) | Allow Terminal to control System Events (Privacy & Security → Automation) |
| Today shows no apps (Linux) | `sudo apt install xdotool xprintidle espeak-ng` |
| Training ran out of GPU memory | It steps down by itself. To force smaller: `TRAIN_STEPS=200`, close games and Chrome |

---

## License

MIT. See [LICENSE](LICENSE). Bundled fonts and `ui/vendor` libraries keep their own licenses (in `ui/fonts/` and the file headers).

Built by Bhishu, with coding help from Claude (Anthropic).
