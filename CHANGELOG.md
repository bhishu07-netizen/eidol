# EIDOL changelog

## v16.3 (21 Dec 2026): build mode, parts 1 and 2

**Before:** asking EIDOL to build something gave one long agent run you couldn't follow.
**After:** "let's build a to-do app" gives a clear plan in its own project folder, and pressing Start building
runs it step by step while the plan card shows each file, command and result live.

- **Part 1, the plan:** spotted from "let's build / build me / make me a … app", Hinglish like "… app banate hain",
  `/build …`, or the new **build** switch. The plan is 4 to 8 steps, saved to `data/builds/` and as `PLAN.md` in a new
  folder under `EIDOL-Builds` (setting: `BUILDS_DIR`). Questions like "how do I build a website?" stay normal chat.
- **Part 2, watch it build:** one fresh, short conversation per step with a smaller tool list (fast on 4 GB),
  live step status, file and command rows, the brain's words as a quiet live line, a progress bar, and the orb label
  "step 2 of 4". Stop works between actions; Continue picks up at the first unfinished step.
- **Project-only file tools:** `write_project_file` and `edit_project_file` can't leave the build's folder (no `../`,
  no outside absolute paths, no symlinks out, no `.git`), so they don't ask each time. Commands still ask first.
- **Chats remember builds:** after a restart the plan cards come back in the chat.
- Normal chat is unchanged: its tool list and prompt are the same, so its prompt cache and speed are the same.

## v16.2 (19 Dec 2026): the EIDOL Memory look

**Before:** a dark chat window with a sidebar.
**After:** the same look as the EIDOL Memory site: pearl lilac background, a live liquid-chrome orb, serif headlines,
mono labels and a glass chat panel. Everything from v16.1 works as before, including word-by-word streaming.

- **The orb is EIDOL's state.** It ripples with your voice while listening, its warm core glows while thinking or
  using a tool, and it pulses violet while speaking. Hold the orb (or the mic button, or Space) to talk.
  It's drawn by a small WebGL shader at reduced resolution, pauses when the tab is hidden, and falls back to a
  CSS orb if WebGL is off. No library, no network.
- **One screen, no page scroll.** Only the chat and the Memory list scroll. Checked at 1536x864, 1366x768,
  iPad (820x1180) and phone (390x844). On phones and iPads the orb becomes a small header above the chat.
- **Chats** sit as pills across the top of the panel (the open one stays in view), with New chat beside them.
- **Fonts:** Cormorant Garamond, Figtree and JetBrains Mono, all self-hosted in `ui/fonts` (SIL OFL). Nothing is
  loaded from Google or any CDN.
- **New icons:** the chrome orb on lilac for the tab, the iPad home screen and the app manifest. The pairing page
  matches the new look.
- **Fix:** pressing Space in the Memory "remember" box no longer starts push-to-talk (spaces were being dropped).

## v16.1 (19 Dec 2026): replies in seconds

**Before:** on an RTX 3050 4 GB laptop a reply could take 2 to 3 minutes, and nothing showed until it was done.
**After:** replies start appearing (and being spoken) within seconds, word by word.

- **Streaming:** the local brain and every cloud brain now stream. The chat shows the reply as it's written, and
  EIDOL starts speaking the first paragraph while the rest is still coming.
- **GPU kept for the brain:** Whisper (`WHISPER_DEVICE=auto`) and the memory-search model (`EMBED_ON_GPU=false`)
  use the CPU unless the GPU has 6 GB or more, so the brain stays 100% on the GPU.
- **Prompt cache:** the system prompt and tool list no longer change between messages (time, current app and
  recalled memories now ride on your message), so Ollama reuses its cache instead of re-reading ~3,000 tokens.
- **Warm start:** the brain is loaded and its prompt pre-read when EIDOL starts; `KEEP_ALIVE=2h` keeps it loaded.
- **Fits 4 GB:** default `CONTEXT=6144` (was 8192); the start scripts turn on Ollama flash attention and q8 cache.
  Every call uses the same context size, so Ollama never reloads the model between calls.
- **History that fits:** old chat is trimmed to fit the context window, and long tool outputs from earlier turns
  are shortened, instead of Ollama silently cutting the start of the prompt.
- **Memory search can't hold a reply:** skipped for small talk, and capped at `RECALL_BUDGET_MS=1500`.
- **Auto (free cloud) is cloud-first with a quick fallback:** fastest providers first (`CLOUD_ORDER`), 4 s to
  connect and 15 s to start answering, failing providers rested for 2 min to 1 hour, then the local brain.
  A provider that breaks mid-reply is cleared from the screen before the next one answers.
- **Fixes:** Mistral now accepts EIDOL's tool calls (9-character ids). Picking Auto no longer shows
  "model auto isn't downloaded". Provider models can be changed with `<NAME>_MODEL` in `.env`.
- **Speed test:** `speedtest.bat` / `speedtest.command` / `speedtest.sh` prints time to first word and total time
  for the local brain (cold and warm, with how much of it is on the GPU), each cloud brain with a key, memory
  search and Whisper, plus plain-language advice. Reports are saved in `data/`.
- **Wording:** README, start window, the app's privacy card and EIDOL's own prompt now say clearly that it's local
  by default and that a cloud brain, if you pick one, sends your messages to that provider.
- **Upgrading:** the start scripts add new settings from `.env.example` to your existing `.env` and keep your values.
  If your old `.env` says `CONTEXT=8192`, change it to `6144` (or let the speed test tell you if 8192 fits).

## v16 (13 Dec 2026)
Free cloud brains (Auto), agent tools with approval, Whisper voice + wake word, Mirror, iPad pairing, ESP32 body.
