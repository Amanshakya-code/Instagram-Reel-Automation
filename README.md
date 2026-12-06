<div align="center">

<img src="docs/banner.svg" alt="ReelForge: autonomous Instagram Reel studio" width="100%">

<a href="#-quick-start"><img src="https://readme-typing-svg.demolab.com?font=Fira+Code&weight=600&size=20&duration=2800&pause=700&color=FFD60A&center=true&vCenter=true&width=720&lines=Finds+what's+trending+right+now+%F0%9F%93%A1;Writes+the+script+like+a+creator+%E2%9C%8D%EF%B8%8F;An+AI+critic+decides+if+it+will+go+viral+%F0%9F%A7%A0;Edits+%26+renders+at+60fps+%F0%9F%8E%AC;Writes+caption+%2B+trending+hashtags+%23%EF%B8%8F%E2%83%A3;Uploads+to+Instagram+after+your+OK+%F0%9F%93%A4" alt="What ReelForge does"></a>

<p>
<img src="https://img.shields.io/badge/python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.11+">
<img src="https://img.shields.io/badge/FastAPI-live%20dashboard-009688?style=for-the-badge&logo=fastapi&logoColor=white" alt="FastAPI">
<img src="https://img.shields.io/badge/Claude-AI%20writer%20%2B%20critic-D97757?style=for-the-badge&logo=anthropic&logoColor=white" alt="Claude">
<img src="https://img.shields.io/badge/video-1080%C3%971920%20%40%2060fps-E24D8B?style=for-the-badge&logo=ffmpeg&logoColor=white" alt="60fps">
<img src="https://img.shields.io/badge/Playwright-Instagram%20upload-2EAD33?style=for-the-badge&logo=playwright&logoColor=white" alt="Playwright">
</p>

<b>Trend → Script → AI critic → 60fps video → hashtags → Instagram</b><br>
<sub>A pipeline that makes Reels from scratch. You watch every step live in an editor-style studio.</sub>

</div>

---

## ✨ Watch it work

<div align="center">
<img src="docs/pipeline.svg" alt="Animated pipeline" width="100%">
</div>

<br>

<div align="center">
<img src="docs/studio.gif" alt="ReelForge Live Studio: the agent writing, editing and rendering a reel" width="100%">
<br><sub><b>🎬 Live Studio</b>: an AI agent picks trends, types the script, gets critiqued, drags clips onto the timeline, compares fonts and themes, renders and plays the final cut.</sub>
</div>

---

## 🚀 Features

<table>
<tr>
<td width="50%" valign="top">

### 📡 Trend radar
Pulls live signals from **Google Trends** (your region), **Hacker News**, **Wikipedia** top pages and **Reddit**. The AI turns them into reel angles that fit your niche, skips topics you covered recently, and avoids tragedies and politics.

### ✍️ Script writer ⇄ 🧠 Virality critic
Claude writes **competing scripts**: hook, scenes, on-screen text, emoji, CTA and loop line. A separate critic scores each one on hook strength, retention, shareability, trend timing, niche fit and **your own past performance**. Weak scripts are sent back with fixes. If nothing is good enough, no video is made.

</td>
<td width="50%" valign="top">

### 🎬 60fps editor
Neural voice-over with word-level timing, karaoke captions with word pop, scene titles, emoji, crossfades and Ken-Burns motion. The renderer **analyses colour themes, fonts and caption pacing** and picks the best of each. Output: H.264 **1080×1920 @ 60 fps** with AAC audio.

### #️⃣ Copy & 📤 upload
Title, a keyword-rich caption, a 3-tier hashtag mix and the best posting hours. Then a real browser posts the reel to Instagram, saving a screenshot at every step. **Nothing is posted without your approval** unless you turn on auto-publish.

</td>
</tr>
</table>

### 🖥️ Dashboard and Studio

| Pipeline board | Live Studio: edit and render |
|:---:|:---:|
| <img src="docs/dashboard.png" alt="Pipeline board"> | <img src="docs/studio-render.png" alt="Studio render"> |
| **Live Studio: script ⇄ critic** | **Live Studio: picking clips, fonts and themes** |
| <img src="docs/studio-script.png" alt="Studio script"> | <img src="docs/studio-edit.png" alt="Studio edit"> |

- **Pipeline board**: six stage columns with live sub-steps, logs and output.
- **Live Studio**: watch an agent write, edit and render, with speed controls, replay and a run picker.
- **Approval queue**: watch the reel, tweak the caption and hashtags, approve or reject.
- **Library & analytics**: type in real views and likes; the critic learns from them on the next run.
- **Scheduler**: for example, a reel every 8 h with a daily cap.

---

## ⚡ Quick start

> **Requirements:** Windows 10/11 (macOS/Linux work with the manual steps), **Python 3.11+**, and an internet connection. ffmpeg is installed automatically through `imageio-ffmpeg`.

### 1 · Get the code

```bash
git clone https://github.com/Amanshakya-code/Instagram-Reel-Automation.git
cd Instagram-Reel-Automation
```

### 2 · Install and launch

**Windows (one click):** double-click **`start.bat`**. On the first run it creates `.venv`, installs everything and downloads Chromium, then opens the dashboard.

<details>
<summary><b>Manual install (Windows / macOS / Linux)</b></summary>

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
python -m playwright install chromium
python run.py
```
</details>

The dashboard opens at **http://127.0.0.1:8765** and the Live Studio at **http://127.0.0.1:8765/studio**.

### 3 · Add your keys (optional but recommended)

```bash
cp .env.example .env      # Windows: copy .env.example .env
```

| Variable | What it unlocks | Where to get it |
|---|---|---|
| `ANTHROPIC_API_KEY` | Real AI topic picking, script writing and critic | [console.anthropic.com](https://console.anthropic.com/) |
| `PEXELS_API_KEY` | Matching stock photos behind every scene | [pexels.com/api](https://www.pexels.com/api/) (free) |

> 💡 Without any keys, ReelForge still runs end to end in **offline mode**, using template scripts and procedural animated backgrounds. It's good for trying it out.
>
> 🔒 `.env` is git-ignored. Never commit your keys.

### 4 · Connect Instagram (once)

Dashboard → **Settings → Open Instagram login window**, then log in **yourself** in the window that opens. The session is stored locally in `data/browser_profile/`, which is git-ignored. ReelForge **never sees or types your password**.

### 5 · Make a reel 🎉

Click **▶ Run pipeline**. The Live Studio opens and you can watch the reel being made. When it's done, open **Approval queue** → watch → edit the caption if you like → **Approve & publish**.

---

## 🧠 How it works

```mermaid
flowchart LR
    A[📡 Trend radar<br/><sub>Google · HN · Wiki · Reddit</sub>] --> B[✍️ Script writer]
    B --> C{🧠 Virality critic<br/><sub>score ≥ min_score?</sub>}
    C -- revise with fixes --> B
    C -- best draft --> D[🎬 60fps render<br/><sub>voice · captions · motion</sub>]
    C -- all too weak --> X[⛔ Run rejected]
    D --> E["#️⃣ Title, caption & hashtags"]
    E --> F{✅ Your approval}
    F -- approve --> G[📤 Instagram upload]
    G --> H[(📊 Your metrics)]
    H -. history feeds the critic .-> C
```

<details>
<summary><b>Stage-by-stage details</b></summary>

| Stage | File | What happens |
|---|---|---|
| Trends | `reelforge/stages/trends.py` | Collects live signals, dedupes and ranks them, and lets the AI choose `topics_per_run` angles that fit your niche. Falls back to evergreen topics when offline. |
| Script | `reelforge/stages/script.py` | Hook, 4–7 scenes (narration, on-screen text, visual keyword, emoji), CTA and loop line, written for the target length. |
| Critic | `reelforge/stages/critic.py` | Six scores plus predicted views. It uses your published reels' metrics, by category, hook style, length and posting hour, as history. Revises up to `max_revisions` times. |
| Video | `reelforge/stages/video.py` | edge-tts voice with word boundaries, theme/font/pacing analysis, Pillow compositor → ffmpeg (libx264 CRF 19, 60 fps, AAC). |
| Metadata | `reelforge/stages/metadata.py` | Title, caption with keywords and a comment-bait question, 8–15 hashtags (trending + niche + broad), best posting hours. |
| Upload | `reelforge/stages/upload.py` | Playwright with a persistent Chromium profile: Create → Post → file → 9:16 → Next → caption → Share, with a screenshot per step. |

</details>

<details>
<summary><b>Project structure</b></summary>

```
├── run.py                  # entry point (dashboard, or --once for a single CLI run)
├── start.bat               # one-click Windows setup + launch
├── config.yaml             # all settings (the dashboard edits this file)
├── .env.example            # copy to .env for API keys
├── assets/music/           # drop royalty-free .mp3 files here for background music
├── docs/                   # README images
└── reelforge/
    ├── orchestrator.py     # runs the stages, script⇄critic loop, approval, scheduler
    ├── server.py           # FastAPI REST + Server-Sent Events
    ├── llm.py              # Claude structured outputs, with offline fallback
    ├── db.py               # SQLite (runs, stages, logs, reels, trends)
    ├── stages/             # trends · script · critic · video · metadata · upload
    └── static/             # index.html (dashboard) · studio.html (Live Studio)
```
Generated at runtime and git-ignored: `data/` (database and browser session) and `output/` (reels).
</details>

---

## ⚙️ Configuration

Everything lives in **`config.yaml`** and can be edited from the dashboard's **Settings** page:

```yaml
channel:  { niche: "tech, AI and mind-blowing science facts", tone: "energetic, punchy" }
trends:   { geo: IN, topics_per_run: 3 }
script:   { target_seconds: 35, max_revisions: 2 }
critic:   { min_score: 70 }          # scripts below this never get rendered
video:    { fps: 60, voice: en-US-AndrewMultilingualNeural, theme: auto }
upload:   { auto_publish: false }    # keep false to review every reel first
scheduler:{ enabled: false, every_hours: 8, max_reels_per_day: 3 }
llm:      { model: claude-opus-5-5, effort: medium }
```

**CLI single run:** `python run.py --once` · **Custom port:** `python run.py --port 9000` · **No auto-open:** `python run.py --no-browser`

---

## 📈 The feedback loop

Open **Library & analytics** and enter real **views, likes, comments, shares and saves** for each published reel. On every run the critic reads this history and learns which topics, hook styles, lengths and posting times work **for your audience**.

---

## 🛡️ Privacy & safety

- 🔑 API keys stay in `.env`, and the Instagram session stays in `data/browser_profile/`. Both are **git-ignored**.
- 🙈 ReelForge never asks for, stores or types your Instagram password. You log in yourself.
- ✅ **Approval required by default**, so AI-written facts can be checked before anything goes live.
- 🐢 Keep volume reasonable (1–3 reels per day). Heavy automated posting can get an account rate-limited.
- 🧩 Instagram changes its web UI often. If an upload step breaks, check `upload_XX_error.png` in the run folder.

## 🧰 Troubleshooting

| Problem | Fix |
|---|---|
| Header says *Claude offline · templates* | Add `ANTHROPIC_API_KEY` to `.env` and restart. |
| Runs get *rejected by the critic* | Expected in offline mode: template scripts score about 60–70. Add an API key, or lower `critic.min_score`. |
| Reddit shows *blocked / empty* | Reddit often blocks anonymous clients. The other sources still work. |
| Upload waits on the login screen | Use **Settings → Open Instagram login window** and log in once. |
| Port 8765 is busy | `python run.py --port 9000` |

---

<div align="center">

<sub>Built with Python · FastAPI · Claude · Pillow · ffmpeg · edge-tts · Playwright</sub><br>
<sub>⭐ Star the repo if ReelForge saved you an afternoon of editing.</sub>

</div>
