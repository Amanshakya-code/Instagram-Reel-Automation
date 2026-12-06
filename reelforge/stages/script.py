"""Stage 2 — Script writer. Produces a scene-by-scene reel script (hook -> body -> CTA)."""
from __future__ import annotations

from .. import llm

HOOK_STYLES = ["question", "shocking-stat", "myth-buster", "you-wont-believe", "pov",
               "countdown", "secret-reveal", "challenge"]

SCRIPT_SCHEMA = {
    "type": "object",
    "properties": {
        "hook": {"type": "string", "description": "first spoken line, <= 12 words, stops the scroll"},
        "hook_on_screen": {"type": "string", "description": "big on-screen text for the first 2 s, <= 6 words"},
        "hook_style": {"type": "string", "enum": HOOK_STYLES},
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "narration": {"type": "string"},
                    "on_screen_text": {"type": "string", "description": "<= 5 words, punchy"},
                    "visual_keyword": {"type": "string", "description": "2-3 word stock-photo search term"},
                    "emoji": {"type": "string"},
                },
                "required": ["narration", "on_screen_text", "visual_keyword", "emoji"],
                "additionalProperties": False,
            },
        },
        "cta": {"type": "string", "description": "closing line that drives follows/comments/saves"},
        "loop_line": {"type": "string", "description": "optional final words that loop back into the hook"},
    },
    "required": ["hook", "hook_on_screen", "hook_style", "scenes", "cta", "loop_line"],
    "additionalProperties": False,
}


def word_count(s: dict) -> int:
    text = " ".join([s["hook"]] + [x["narration"] for x in s["scenes"]] + [s["cta"]])
    return len(text.split())


def full_narration(s: dict) -> str:
    parts = [s["hook"]] + [x["narration"] for x in s["scenes"]] + [s["cta"]]
    if s.get("loop_line"):
        parts.append(s["loop_line"])
    return " ".join(p.strip() for p in parts if p.strip())


def write(ctx, topic: dict, feedback: list[str] | None = None, previous: dict | None = None) -> tuple[dict, str]:
    cfg = ctx.cfg
    ch = cfg["channel"]
    secs = cfg["script"]["target_seconds"]
    words = int(secs * 2.6)  # ~2.6 spoken words per second for an energetic voice

    def fallback():
        t = topic["topic"]
        return {
            "hook": f"Nobody talks about this, but {t.lower()} will blow your mind.",
            "hook_on_screen": "WAIT FOR IT 🤯",
            "hook_style": "you-wont-believe",
            "scenes": [
                {"narration": f"Here's the thing about {t.lower()}. Most people have it completely wrong.",
                 "on_screen_text": "Most get it wrong", "visual_keyword": t.split()[0] if t else "mystery", "emoji": "🤔"},
                {"narration": f"{topic.get('angle', t)}. And the reason is simpler than you think.",
                 "on_screen_text": "The real reason", "visual_keyword": "science lab", "emoji": "🔬"},
                {"narration": "Scientists and engineers have been studying this for years, and the data keeps surprising them.",
                 "on_screen_text": "The data is wild", "visual_keyword": "data technology", "emoji": "📊"},
                {"narration": "Once you see it, you can never unsee it. Next time it happens, you'll know exactly why.",
                 "on_screen_text": "Now you know", "visual_keyword": "city night", "emoji": "💡"},
            ],
            "cta": "Follow for one mind-blowing fact every day, and send this to someone who needs to know.",
            "loop_line": "",
        }

    fb = ""
    if feedback:
        fb = ("\n\nA virality critic reviewed your previous draft and asked for these fixes — apply all of them:\n- "
              + "\n- ".join(feedback))
        if previous:
            fb += f"\n\nPrevious draft hook: {previous.get('hook')}"

    data, src = llm.ask_json(
        system=("You write scripts for viral Instagram Reels. You know retention: a hook in the first "
                "1.5 seconds, a pattern interrupt every 3-5 seconds, one idea per scene, concrete numbers, "
                "no filler, no 'hey guys', and an ending that makes people comment, save, or rewatch. "
                "Every factual claim must be accurate; if unsure, phrase it carefully."),
        prompt=(f"Topic: {topic['topic']}\nAngle: {topic.get('angle', '')}\nWhy now: {topic.get('why_now', '')}\n"
                f"Channel niche: {ch['niche']}\nAudience: {ch['audience']}\nTone: {ch['tone']}\n"
                f"Language: {ch['language']}\n\n"
                f"Write a {secs}-second reel (~{words} spoken words total across hook, scenes and CTA), "
                f"4-7 scenes.{fb}"),
        schema=SCRIPT_SCHEMA, fallback=fallback)
    return data, src
