"""Stage 4 — 1080x1920 @ 60 fps reel renderer.

Pipeline:  narration -> neural TTS (edge-tts, word timings) -> per-scene backgrounds
(Pexels stock photos with Ken-Burns motion, or procedural animated gradients) ->
frame-by-frame compositing in Pillow (hook card, scene titles, karaoke captions with
word pop, progress bar) -> raw frames piped straight into ffmpeg (H.264, 60 fps, AAC).
"""
from __future__ import annotations

import asyncio
import hashlib
import math
import random
import re
import subprocess
import wave
from pathlib import Path

import imageio_ffmpeg
import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .. import config
from .script import full_narration

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

THEMES = {
    "neon":   [(124, 58, 237), (236, 72, 153), (14, 165, 233)],
    "sunset": [(251, 113, 133), (249, 115, 22), (139, 92, 246)],
    "ocean":  [(6, 182, 212), (37, 99, 235), (16, 185, 129)],
    "forest": [(34, 197, 94), (20, 83, 45), (234, 179, 8)],
    "mono":   [(80, 80, 90), (30, 30, 40), (160, 160, 170)],
}
ACCENT = (255, 214, 10)

FONT_CANDIDATES = ["C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf",
                   "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
                   "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
BLACK_CANDIDATES = ["C:/Windows/Fonts/seguibl.ttf", "C:/Windows/Fonts/ariblk.ttf"] + FONT_CANDIDATES
EMOJI_FONT = "C:/Windows/Fonts/seguiemj.ttf"

_font_cache: dict = {}
_black_override: list[str] = []   # set by choose_font() for the current render

# Caption/title font candidates the renderer compares (name, file, css family/weight for the Studio)
FONT_OPTIONS = [
    {"name": "Segoe UI Black", "path": "C:/Windows/Fonts/seguibl.ttf", "css": "'Segoe UI Black','Segoe UI'", "weight": 900, "heft": 1.0},
    {"name": "Arial Black", "path": "C:/Windows/Fonts/ariblk.ttf", "css": "'Arial Black'", "weight": 900, "heft": 0.95},
    {"name": "Impact", "path": "C:/Windows/Fonts/impact.ttf", "css": "Impact", "weight": 400, "heft": 0.9},
    {"name": "Segoe UI Bold", "path": "C:/Windows/Fonts/segoeuib.ttf", "css": "'Segoe UI'", "weight": 700, "heft": 0.78},
    {"name": "Arial Bold", "path": "C:/Windows/Fonts/arialbd.ttf", "css": "Arial", "weight": 700, "heft": 0.72},
]


def font(size: int, black=False) -> ImageFont.FreeTypeFont:
    key = (size, black, tuple(_black_override))
    if key not in _font_cache:
        for p in ((_black_override + BLACK_CANDIDATES) if black else FONT_CANDIDATES):
            if Path(p).exists():
                _font_cache[key] = ImageFont.truetype(p, size)
                break
        else:
            _font_cache[key] = ImageFont.load_default(size)
    return _font_cache[key]


# ---------------------------------------------------------------- audio / TTS

def _norm(w: str) -> str:
    return re.sub(r"[^\w]", "", w.lower())


async def _edge_tts(text: str, voice: str, rate: str, mp3: Path) -> list[dict]:
    import edge_tts

    try:
        com = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
    except TypeError:  # older edge-tts versions
        com = edge_tts.Communicate(text, voice, rate=rate)
    marks = []
    with open(mp3, "wb") as f:
        async for chunk in com.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                marks.append({"text": chunk["text"], "start": chunk["offset"] / 1e7,
                              "end": (chunk["offset"] + chunk["duration"]) / 1e7})
    return marks


def _sapi_tts(text: str, wav: Path):
    import pyttsx3

    eng = pyttsx3.init()
    eng.setProperty("rate", 185)
    eng.save_to_file(text, str(wav))
    eng.runAndWait()


def _wav_duration(wav: Path) -> float:
    with wave.open(str(wav)) as w:
        return w.getnframes() / w.getframerate()


def synthesize(ctx, text: str, workdir: Path) -> tuple[Path, float, list[dict]]:
    vcfg = ctx.cfg["video"]
    mp3, wav = workdir / "voice.mp3", workdir / "voice.wav"
    marks: list[dict] = []
    try:
        marks = asyncio.run(_edge_tts(text, vcfg["voice"], vcfg.get("voice_rate", "+0%"), mp3))
        subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", str(mp3), "-ar", "48000", "-ac", "2", str(wav)],
                       check=True)
        ctx.log(f"Neural voice: {vcfg['voice']} ({len(marks)} word timings)")
    except Exception as e:
        ctx.log(f"edge-tts unavailable ({type(e).__name__}); falling back to Windows SAPI voice", "warn")
        raw = workdir / "voice_raw.wav"
        _sapi_tts(text, raw)
        subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", str(raw), "-ar", "48000", "-ac", "2", str(wav)],
                       check=True)
    return wav, _wav_duration(wav), marks


def align_words(words: list[str], marks: list[dict], duration: float) -> list[tuple[float, float]]:
    """Map each script word to (start, end) seconds using TTS word boundaries when present."""
    times: list[tuple[float, float] | None] = [None] * len(words)
    j = 0
    for i, w in enumerate(words):
        nw = _norm(w)
        for k in range(j, min(j + 4, len(marks))):
            nm = _norm(marks[k]["text"])
            if nm and (nm == nw or nm in nw or nw in nm):
                times[i] = (marks[k]["start"], marks[k]["end"])
                j = k + 1
                break
    # Fill gaps: proportional by character length between known anchors
    if not any(times):
        total = sum(len(w) + 1 for w in words)
        t, out = 0.0, []
        for w in words:
            d = duration * (len(w) + 1) / total
            out.append((t, t + d))
            t += d
        return out
    for i in range(len(words)):
        if times[i] is None:
            prev_end = next((times[k][1] for k in range(i - 1, -1, -1) if times[k]), 0.0)
            nxt = next((times[k][0] for k in range(i + 1, len(words)) if times[k]), duration)
            gap_words = [k for k in range(i, len(words)) if times[k] is None]
            run_len = 1
            for k in gap_words[1:]:
                if k == gap_words[0] + run_len:
                    run_len += 1
            step = max((nxt - prev_end) / run_len, 0.05)
            times[i] = (prev_end, prev_end + step)
    return times  # type: ignore[return-value]


# ---------------------------------------------------------------- backgrounds

def fetch_pexels(keyword: str, cache: Path) -> Image.Image | None:
    key = config.env("PEXELS_API_KEY")
    if not key:
        return None
    fname = cache / (hashlib.md5(keyword.encode()).hexdigest() + ".jpg")
    try:
        if not fname.exists():
            r = requests.get("https://api.pexels.com/v1/search",
                             params={"query": keyword, "orientation": "portrait", "per_page": 5},
                             headers={"Authorization": key}, timeout=15)
            r.raise_for_status()
            photos = r.json().get("photos", [])
            if not photos:
                return None
            url = random.choice(photos)["src"]["large2x"]
            fname.write_bytes(requests.get(url, timeout=30).content)
        return Image.open(fname).convert("RGB")
    except Exception:
        return None


class PhotoBG:
    """Ken-Burns zoom + pan over a still photo."""

    def __init__(self, img: Image.Image, W: int, H: int, seed: int):
        scale = max(W * 1.18 / img.width, H * 1.18 / img.height)
        self.img = img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)
        self.img = Image.eval(self.img, lambda v: int(v * 0.72))  # darken for text legibility
        self.W, self.H = W, H
        rnd = random.Random(seed)
        self.zoom_in = rnd.random() > 0.5
        self.dx, self.dy = rnd.uniform(-1, 1), rnd.uniform(-1, 1)

    def frame(self, p: float) -> Image.Image:
        z = 1.0 + 0.15 * (p if self.zoom_in else 1 - p)
        cw, ch = self.img.width / z, self.img.height / z
        cw, ch = max(cw, self.W * 1.0), max(ch, self.H * 1.0)
        mx, my = (self.img.width - cw) / 2, (self.img.height - ch) / 2
        x0 = mx + self.dx * mx * (p - 0.5)
        y0 = my + self.dy * my * (p - 0.5)
        return self.img.resize((self.W, self.H), Image.BILINEAR, box=(x0, y0, x0 + cw, y0 + ch))


class GradientBG:
    """Procedural animated plasma gradient (no assets needed)."""

    LW, LH = 108, 192

    def __init__(self, colors, W, H, seed):
        self.W, self.H = W, H
        self.c = np.array(colors, dtype=np.float32)
        rnd = np.random.default_rng(seed)
        self.ph = rnd.uniform(0, 6.28, size=6)
        y, x = np.mgrid[0:self.LH, 0:self.LW].astype(np.float32)
        self.x, self.y = x / self.LW, y / self.LH

    def frame(self, t: float) -> Image.Image:
        x, y, ph = self.x, self.y, self.ph
        a = 0.5 + 0.5 * np.sin(3.0 * x + 1.7 * t * 0.6 + ph[0]) * np.cos(2.0 * y - t * 0.4 + ph[1])
        b = 0.5 + 0.5 * np.sin(2.5 * y + t * 0.5 + ph[2] + 2.0 * np.sin(x * 3 + t * 0.3))
        c = 0.5 + 0.5 * np.cos(4.0 * np.hypot(x - 0.5 - 0.2 * math.sin(t * 0.5), y - 0.5) - t * 0.8 + ph[3])
        w = np.stack([a, b, c], -1) + 0.2   # epsilon keeps the mix stable (no blown-out primaries)
        w = w / w.sum(-1, keepdims=True)
        rgb = (w @ self.c) * (0.55 + 0.25 * c[..., None])
        # Soft drifting bokeh orbs for depth
        for i in range(6):
            ox = 0.5 + 0.42 * math.sin(t * (0.13 + i * 0.03) + ph[i] * 3)
            oy = (1.1 - ((t * (0.025 + i * 0.006) + ph[i] / 6.28) % 1.25))
            d2 = ((x - ox) * 0.5625) ** 2 + (y - oy) ** 2
            rgb += (np.exp(-d2 / (0.0012 + 0.0009 * (i % 3))) * 70)[..., None]
        img = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8))
        return img.resize((self.W, self.H), Image.BILINEAR)


# ---------------------------------------------------------------- text helpers

def draw_text_center(img: Image.Image, text: str, cy: int, size: int, fill=(255, 255, 255),
                     max_w: int = 940, black=True, stroke=10, scale=1.0, alpha=1.0):
    """Word-wrapped, stroked, centered text. Draws on a layer so scale/alpha animate."""
    size = max(8, int(size * scale))
    f = font(size, black)
    words, lines, cur = text.split(), [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if f.getlength(test) <= max_w or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    lh = int(size * 1.12)
    total = lh * len(lines)
    W = img.width
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    y = cy - total // 2
    for ln in lines:
        x = (W - f.getlength(ln)) / 2
        d.text((x, y), ln, font=f, fill=fill + (255,), stroke_width=max(2, int(stroke * scale)),
               stroke_fill=(0, 0, 0, 255))
        y += lh
    if alpha < 1:
        a = layer.getchannel("A").point(lambda v: int(v * alpha))
        layer.putalpha(a)
    img.alpha_composite(layer)
    return total


_EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF☀-➿️‍⬀-⯿]+")


def split_emoji(text: str) -> tuple[str, str]:
    """Text fonts can't draw emoji (they show as boxes), so render them separately."""
    emo = "".join(_EMOJI_RE.findall(text or ""))
    return re.sub(r"\s+", " ", _EMOJI_RE.sub("", text or "")).strip(), emo


def emoji_img(ch: str, size: int) -> Image.Image | None:
    if not ch or not Path(EMOJI_FONT).exists():
        return None
    try:
        f = ImageFont.truetype(EMOJI_FONT, 109)
        im = Image.new("RGBA", (160, 160), (0, 0, 0, 0))
        ImageDraw.Draw(im).text((80, 80), ch, font=f, embedded_color=True, anchor="mm")
        bbox = im.getbbox()
        if not bbox:
            return None
        return im.crop(bbox).resize((size, size), Image.LANCZOS)
    except Exception:
        return None


def make_overlay(W, H) -> Image.Image:
    """Top+bottom darkening gradient so captions read on any background."""
    g = np.zeros((H, 1), dtype=np.float32)
    yy = np.linspace(0, 1, H)
    g[:, 0] = np.clip(0.55 - yy * 2.2, 0, 1) * 200 + np.clip((yy - 0.45) * 1.6, 0, 1) * 170
    a = np.repeat(g, W, axis=1).astype(np.uint8)
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ov.putalpha(Image.fromarray(a))
    return ov


def ease_out_back(x: float) -> float:
    c1, c3 = 1.70158, 2.70158
    x = min(max(x, 0), 1)
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


# ---------------------------------------------------------------- design decisions

def _hex(c) -> str:
    return "#%02x%02x%02x" % tuple(int(v) for v in c)


def _lum(c) -> float:
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = c
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def choose_theme(topic: str, forced: str) -> dict:
    """Score each palette for caption legibility (white text contrast) and visual energy."""
    import colorsys
    jitter = int(hashlib.md5(topic.encode()).hexdigest(), 16)
    cands = []
    for i, (name, cols) in enumerate(THEMES.items()):
        mean = [sum(c[k] for c in cols) / 3 * 0.62 for k in range(3)]   # plasma renders ~62% brightness
        contrast = (1.05) / (_lum(mean) + 0.05)
        sat = sum(colorsys.rgb_to_hsv(*(v / 255 for v in c))[1] for c in cols) / 3
        variety = len({tuple(v // 64 for v in c) for c in cols}) / 3
        score = round(100 * (0.45 * min(contrast / 12, 1) + 0.35 * sat + 0.12 * variety)
                      + ((jitter >> (i * 3)) % 8), 1)
        cands.append({"name": name, "colors": [_hex(c) for c in cols], "contrast": round(contrast, 1),
                      "saturation": round(sat, 2), "score": score})
    cands.sort(key=lambda c: -c["score"])
    chosen = forced if forced in THEMES else cands[0]["name"]
    return {"candidates": cands, "chosen": chosen,
            "reason": "set in Settings" if forced in THEMES else "best contrast + energy score"}


def build_chunks(words: list[str], n: int) -> list[list[int]]:
    chunks, cur = [], []
    for i, w in enumerate(words):
        cur.append(i)
        if len(cur) == n or re.search(r"[.,!?;:]$", w):
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    return chunks


def choose_font(words: list[str], W: int) -> dict:
    """Measure every candidate font on this script's actual caption lines."""
    lines = [" ".join(words[i] for i in ch).upper() for ch in build_chunks(words, 3)]
    cands = []
    for o in FONT_OPTIONS:
        if not Path(o["path"]).exists():
            continue
        f = ImageFont.truetype(o["path"], 92)
        widest = max(f.getlength(l) for l in lines) if lines else 1
        fit = min(1.0, (W - 80) / widest)
        score = round(100 * (0.5 * fit + 0.5 * o["heft"]), 1)
        cands.append({"name": o["name"], "css": o["css"], "weight": o["weight"], "fit": round(fit, 2),
                      "heft": o["heft"], "widest_px": int(widest), "score": score, "path": o["path"]})
    cands.sort(key=lambda c: -c["score"])
    return {"candidates": cands, "chosen": cands[0]["name"] if cands else "default",
            "reason": "widest caption fits the frame with the heaviest weight"}


def choose_chunking(words, times) -> dict:
    """Pick words-per-caption so each caption stays on screen ~0.7-1.2 s (readable, still punchy)."""
    cands = []
    for n in (2, 3, 4):
        chs = build_chunks(words, n)
        durs = [times[c[-1]][1] - times[c[0]][0] for c in chs]
        avg = sum(durs) / max(len(durs), 1)
        score = round(max(0, 100 - abs(avg - 0.95) * 110 - (8 if n == 4 else 0)), 1)
        cands.append({"words": n, "captions": len(chs), "avg_on_screen": round(avg, 2), "score": score})
    cands.sort(key=lambda c: -c["score"])
    return {"candidates": cands, "chosen": cands[0]["words"], "reason": "closest to ~1 s reading time per caption"}


MOTION_PRESETS = [
    {"name": "Hook pop-in", "curve": "ease-out-back", "ms": 350, "track": "titles"},
    {"name": "Active word pop", "curve": "scale 1.18 → 1", "ms": 120, "track": "captions"},
    {"name": "Scene crossfade", "curve": "linear", "ms": 250, "track": "background"},
    {"name": "Ken Burns / plasma drift", "curve": "continuous", "ms": 0, "track": "background"},
    {"name": "Bokeh orbs", "curve": "drift", "ms": 0, "track": "fx"},
    {"name": "Emoji scale-in", "curve": "ease-out-back", "ms": 350, "track": "fx"},
]


# ---------------------------------------------------------------- main render

def render(ctx, topic: dict, script: dict, title: str) -> dict:
    vcfg = ctx.cfg["video"]
    W, H, FPS = vcfg["width"], vcfg["height"], vcfg["fps"]
    workdir: Path = ctx.workdir
    narration = full_narration(script)

    ctx.step("Voice synthesis", "running", vcfg["voice"].split("-")[-1].replace("Neural", ""))
    wav, dur, marks = synthesize(ctx, narration, workdir)
    ctx.step("Voice synthesis", "done", f"{dur:.1f}s audio")
    ctx.step("Word alignment", "running")
    words = narration.split()
    times = align_words(words, marks, dur)
    ctx.step("Word alignment", "done", f"{len(words)} words · {len(marks)} timings")
    total = dur + 0.8
    nframes = int(total * FPS)

    # Scene windows by word index
    segs = [script["hook"]] + [s["narration"] for s in script["scenes"]] + [script["cta"]]
    if script.get("loop_line"):
        segs.append(script["loop_line"])
    bounds, idx = [], 0
    for s in segs:
        n = len(s.split())
        bounds.append((idx, idx + n))
        idx += n
    # Contiguous windows: each scene runs from its first word until the next scene's first word
    starts = [times[a][0] if a < len(times) else dur for a, _ in bounds]
    starts[0] = 0.0
    for k in range(1, len(starts)):
        starts[k] = max(starts[k], starts[k - 1] + 0.05)
    scene_t = [(starts[k], starts[k + 1] if k + 1 < len(starts) else total) for k in range(len(starts))]

    # Backgrounds per scene
    ctx.step("Design analysis", "running", "theme · font · pacing")
    theme_d = choose_theme(topic["topic"], vcfg.get("theme", "auto"))
    theme = theme_d["chosen"]
    colors = THEMES.get(theme, THEMES["neon"])
    font_d = choose_font(words, W)
    _black_override[:] = [c["path"] for c in font_d["candidates"][:1]]
    chunk_d = choose_chunking(words, times)
    ctx.step("Design analysis", "done", f"{theme} · {font_d['chosen']} · {chunk_d['chosen']} words/caption")
    keywords = [topic["topic"]] + [s["visual_keyword"] for s in script["scenes"]] + [topic["topic"], topic["topic"]]
    bgs, photos = [], 0
    cache = config.DATA / "cache"
    ctx.step("Scene backgrounds", "running", "stock photos" if config.env("PEXELS_API_KEY") else "procedural")
    for i in range(len(segs)):
        img = fetch_pexels(keywords[min(i, len(keywords) - 1)], cache)
        if img is not None:
            bgs.append(PhotoBG(img, W, H, i))
            photos += 1
        else:
            rot = colors[i % 3:] + colors[:i % 3]
            bgs.append(GradientBG(rot, W, H, seed=i * 7 + 3))
    ctx.log(f"Backgrounds: {photos} stock photos, {len(segs) - photos} procedural ({theme} theme)")
    ctx.step("Scene backgrounds", "done", f"{len(segs)} scenes · {theme}")
    kinds = ["hook"] + ["scene"] * len(script["scenes"]) + ["cta"] + (["loop"] if script.get("loop_line") else [])
    plan_scenes = []
    for i, bg in enumerate(bgs):
        thumb_i = workdir / f"bg_{i}.jpg"
        (bg.frame(0.3) if isinstance(bg, PhotoBG) else bg.frame(scene_t[i][0] + 0.5)).resize((180, 320)).save(thumb_i, quality=82)
        sc_i = script["scenes"][i - 1] if 0 < i <= len(script["scenes"]) else None
        plan_scenes.append({
            "i": i, "kind": kinds[i], "start": round(scene_t[i][0], 2), "end": round(scene_t[i][1], 2),
            "narration": segs[i],
            "title": (split_emoji(script["hook_on_screen"])[0] if i == 0 else
                      split_emoji(sc_i["on_screen_text"])[0] if sc_i else ("FOLLOW FOR MORE" if kinds[i] == "cta" else "")),
            "emoji": (split_emoji(script["hook_on_screen"])[1][:2] if i == 0 else
                      (sc_i.get("emoji") or "") if sc_i else ("👉" if kinds[i] == "cta" else "")),
            "keyword": keywords[min(i, len(keywords) - 1)],
            "bg": "photo" if isinstance(bg, PhotoBG) else "gradient", "thumb": f"bg_{i}.jpg"})
    music = sorted((config.ASSETS / "music").glob("*.mp3"))
    plan = {"duration": round(total, 2), "fps": FPS, "width": W, "height": H, "frames": nframes,
            "theme": theme, "theme_colors": [_hex(c) for c in colors], "accent": _hex(ACCENT),
            "scenes": plan_scenes, "words": [[w, round(a, 2), round(b, 2)] for w, (a, b) in zip(words, times)],
            "decisions": {"theme": theme_d, "font": font_d, "chunking": chunk_d},
            "motion": MOTION_PRESETS, "audio": {"voice": vcfg["voice"], "duration": round(dur, 2),
                                                 "music": music[0].name if music else None}}
    ctx.partial("video", {"plan": plan})
    ctx.step(f"Render {nframes} frames @ {FPS}fps", "running", "0%")

    overlay = make_overlay(W, H)
    hook_txt, hook_emo = split_emoji(script["hook_on_screen"])
    scene_titles = [hook_txt] + [split_emoji(s["on_screen_text"])[0] for s in script["scenes"]] + ["FOLLOW FOR MORE"]
    if script.get("loop_line"):
        scene_titles.append("")
    emojis = ([emoji_img(hook_emo[:2], 170) if hook_emo else None]
              + [emoji_img(s.get("emoji", "") or split_emoji(s["on_screen_text"])[1][:2], 150) for s in script["scenes"]]
              + [emoji_img("👉", 150), None])

    # Caption chunks: groups of up to 3 words, broken at punctuation
    chunks = build_chunks(words, chunk_d["chosen"])
    chunk_of = {}
    for ci, ch in enumerate(chunks):
        for i in ch:
            chunk_of[i] = ci

    out = workdir / "reel.mp4"
    music = sorted((config.ASSETS / "music").glob("*.mp3"))
    cmd = [FFMPEG, "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-i", str(wav)]
    if music:
        cmd += ["-stream_loop", "-1", "-i", str(music[0]),
                "-filter_complex",
                f"[2:a]volume={vcfg.get('music_volume', 0.12)}[m];[1:a][m]amix=inputs=2:duration=first:dropout_transition=0[a]",
                "-map", "0:v", "-map", "[a]"]
    else:
        cmd += ["-map", "0:v", "-map", "1:a"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
            "-r", str(FPS), "-g", str(FPS * 2), "-c:a", "aac", "-b:a", "192k",
            "-t", f"{total:.3f}", "-movflags", "+faststart", str(out)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)

    thumb = workdir / "thumb.jpg"
    XF = 0.25  # crossfade seconds
    bar_bg = Image.new("RGBA", (W, 12), (255, 255, 255, 60))
    last_pct = -1
    try:
        for fi in range(nframes):
            t = fi / FPS
            si = next((k for k, (a, b) in enumerate(scene_t) if a <= t < b), len(scene_t) - 1)
            a, b = scene_t[si]
            p = (t - a) / max(b - a, 1e-3)
            bg = bgs[si]
            frame = bg.frame(p) if isinstance(bg, PhotoBG) else bg.frame(t)
            if si > 0 and 0 <= t - a < XF:  # crossfade from previous scene
                pb = bgs[si - 1]
                prev = pb.frame(1.0) if isinstance(pb, PhotoBG) else pb.frame(t)
                frame = Image.blend(prev, frame, min(max((t - a) / XF, 0.0), 1.0))
            frame = frame.convert("RGBA")
            frame.alpha_composite(overlay)

            # Scene title (top third) with pop-in
            st = scene_titles[si]
            k = ease_out_back((t - a) / 0.35)
            if si == 0:
                # Hook card: big centered text, first ~2.2 s
                if t < max(2.2, b):
                    em = emojis[0]
                    if em is not None:
                        es = max(1, int(170 * (0.5 + 0.5 * k)))
                        frame.alpha_composite(em.resize((es, es)), ((W - es) // 2, int(H * 0.36) - 230 + (170 - es) // 2))
                    draw_text_center(frame, st.upper(), int(H * 0.36), 118, fill=ACCENT,
                                     scale=0.6 + 0.4 * k, alpha=min(1, (t + 0.05) / 0.2))
            elif st:
                y = int(H * 0.22)
                em = emojis[si] if si < len(emojis) else None
                if em is not None:
                    es = int(150 * (0.5 + 0.5 * k))
                    e2 = em.resize((max(es, 1), max(es, 1)))
                    frame.alpha_composite(e2, ((W - es) // 2, y - 190 + (150 - es) // 2))
                draw_text_center(frame, st.upper(), y, 84, fill=(255, 255, 255), scale=0.7 + 0.3 * k,
                                 alpha=min(1, (t - a) / 0.15))

            # Karaoke caption
            wi = next((i for i, (s0, s1) in enumerate(times) if s0 <= t < s1 + 0.08), None)
            if wi is None:
                wi = next((i for i, (s0, _) in enumerate(times) if s0 > t), len(words)) - 1
            if 0 <= wi < len(words) and t < times[-1][1] + 0.4:
                ch = chunks[chunk_of[wi]]
                f = font(92, True)
                pieces = [words[i].upper() for i in ch]
                widths = [f.getlength(pc) for pc in pieces]
                gap = 26
                tw = sum(widths) + gap * (len(pieces) - 1)
                if tw > W - 80:  # very long words: shrink
                    f = font(int(92 * (W - 80) / tw), True)
                    widths = [f.getlength(pc) for pc in pieces]
                    tw = sum(widths) + gap * (len(pieces) - 1)
                x = (W - tw) / 2
                cy = int(H * 0.68)
                d = ImageDraw.Draw(frame)
                for i, pc, wdt in zip(ch, pieces, widths):
                    active = i == wi
                    if active:
                        pop = 1 + 0.18 * max(0.0, 1 - (t - times[i][0]) / 0.12)
                        fa = font(int(f.size * pop), True)
                        wa = fa.getlength(pc)
                        d.rounded_rectangle((x - 14 - (wa - wdt) / 2, cy - 12, x + wdt + 14 + (wa - wdt) / 2,
                                             cy + fa.size + 18), radius=18, fill=ACCENT + (235,))
                        d.text((x - (wa - wdt) / 2, cy - (fa.size - f.size) / 2), pc, font=fa, fill=(15, 15, 15),
                               stroke_width=0)
                    else:
                        d.text((x, cy), pc, font=f, fill=(255, 255, 255), stroke_width=8, stroke_fill=(0, 0, 0))
                    x += wdt + gap

            # Progress bar
            frame.alpha_composite(bar_bg, (0, 0))
            pw = int(W * t / total)
            if pw > 0:
                frame.alpha_composite(Image.new("RGBA", (pw, 12), ACCENT + (255,)), (0, 0))

            rgb = frame.convert("RGB")
            if fi == int(0.9 * FPS):
                rgb.save(thumb, quality=90)
            if fi % (FPS * 2) == 0 or fi == nframes - 1:  # live preview for the dashboard
                rgb.resize((W // 4, H // 4)).save(workdir / "preview.jpg", quality=80)
                ctx.preview()
            proc.stdin.write(rgb.tobytes())

            pct = int(100 * fi / nframes)
            if pct != last_pct and pct % 5 == 0:
                last_pct = pct
                ctx.progress(pct, f"rendering frame {fi}/{nframes}")
                ctx.step(f"Render {nframes} frames @ {FPS}fps", "running", f"{pct}% · frame {fi}")
        ctx.step(f"Render {nframes} frames @ {FPS}fps", "done", f"{total:.1f}s video")
        ctx.step("Encode H.264 + AAC", "running", "finalising…")
        proc.stdin.close()
        err = proc.stderr.read().decode(errors="ignore")
        if proc.wait() != 0:
            raise RuntimeError(f"ffmpeg failed: {err[-800:]}")
        ctx.step("Encode H.264 + AAC", "done", f"{out.stat().st_size / 1e6:.1f} MB")
        ctx.step("Thumbnail", "done" if thumb.exists() else "skipped", "frame @0.9s")
    except BrokenPipeError:
        err = proc.stderr.read().decode(errors="ignore")
        raise RuntimeError(f"ffmpeg closed the pipe: {err[-800:]}")

    size_mb = out.stat().st_size / 1e6
    ctx.log(f"Rendered {W}x{H} @ {FPS}fps, {total:.1f}s, {nframes} frames, {size_mb:.1f} MB")
    return {"video_path": str(out), "thumb_path": str(thumb), "duration": round(total, 2),
            "fps": FPS, "frames": nframes, "resolution": f"{W}x{H}", "size_mb": round(size_mb, 1),
            "theme": theme, "stock_photos": photos, "word_timings": len(marks), "plan": plan}
