"""Stage 5 — Title, caption, hashtags and best posting time."""
from __future__ import annotations

import re

from .. import llm
from .script import full_narration

META_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "description": "short reel title / cover text, <= 60 chars"},
        "caption": {"type": "string", "description": "IG caption: hook line, 2-4 short lines of value, a question to drive comments"},
        "hashtags": {
            "type": "object",
            "properties": {
                "broad": {"type": "array", "items": {"type": "string"}},
                "niche": {"type": "array", "items": {"type": "string"}},
                "trending": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["broad", "niche", "trending"],
            "additionalProperties": False,
        },
        "keywords": {"type": "array", "items": {"type": "string"}, "description": "SEO keywords for IG search"},
    },
    "required": ["title", "caption", "hashtags", "keywords"],
    "additionalProperties": False,
}


def _clean_tag(t: str) -> str:
    t = re.sub(r"[^\w]", "", t.lstrip("#"))
    return f"#{t.lower()}" if t else ""


def run(ctx, topic: dict, script: dict, insights: dict) -> dict:
    ch = ctx.cfg["channel"]

    def fallback():
        words = [w for w in re.findall(r"[A-Za-z]{4,}", topic["topic"])][:4]
        return {"title": topic["topic"][:60],
                "caption": f"{script['hook']}\n\n{script['scenes'][0]['narration']}\n\nDid you know this? Tell me in the comments 👇",
                "hashtags": {"broad": ["reels", "viral", "explore", "trending", "facts"],
                             "niche": ["sciencefacts", "techfacts", "didyouknow", "mindblown", "learnontiktok"],
                             "trending": words},
                "keywords": words}

    for s in ("Title", "Caption & keywords", "Hashtag mix"):
        ctx.step(s, "running", "writing…")
    data, src = llm.ask_json(
        system=("You are an Instagram growth specialist. You write captions that boost watch-time and comments, "
                "and pick hashtags in a 3-tier mix (broad reach, niche community, trending/topic-specific). "
                "Instagram search is keyword-driven now, so put keywords naturally in the caption."),
        prompt=(f"Topic: {topic['topic']}\nNiche: {ch['niche']}\nAudience: {ch['audience']}\n"
                f"Script: {full_narration(script)}\n\n"
                "Write the title, caption (<= 600 chars, emojis welcome, end with a question), and hashtags: "
                "4 broad, 5 niche, 3-5 trending/topic. No banned or spammy tags."),
        schema=META_SCHEMA, fallback=fallback)

    tags = []
    for tier in ("trending", "niche", "broad"):
        for t in data["hashtags"][tier]:
            c = _clean_tag(t)
            if c and c not in tags:
                tags.append(c)
    tags = tags[:15]  # IG allows 30, but 8-15 relevant tags perform better
    best = insights.get("best_post_hours") or [19, 13, 9]
    ctx.step("Title", "done", data["title"][:28])
    ctx.step("Caption & keywords", "done", f"{len(data['caption'])} chars")
    ctx.step("Hashtag mix", "done", f"{len(tags)} tags")
    ctx.step("Best posting time", "done", ", ".join(f"{h}:00" for h in best[:3]))
    ctx.log(f"Title: {data['title']} · {len(tags)} hashtags via {src}")
    return {"title": data["title"], "caption": data["caption"], "hashtags": tags,
            "keywords": data["keywords"], "best_post_hours": best, "source": src,
            "full_caption": f"{data['caption']}\n.\n.\n{' '.join(tags)}"}
