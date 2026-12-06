"""Runs the stages in order, records everything, and streams progress to the dashboard.

  trends -> script <-> critic (revision loop, best of N topics) -> video -> metadata
         -> approval gate (unless auto_publish) -> upload
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import threading
import time
import traceback
from pathlib import Path

from . import config, db, events
from .stages import critic, metadata, script, trends, upload, video

log = logging.getLogger("reelforge")
STAGES = ["trends", "script", "critic", "video", "metadata", "upload"]
_run_lock = threading.Lock()
_upload_lock = threading.Lock()


class Ctx:
    def __init__(self, run_id: int, cfg: dict, workdir: Path):
        self.run_id, self.cfg, self.workdir = run_id, cfg, workdir
        self.stage = "init"
        self.steps: dict[str, list[dict]] = {}
        for r in db.q("SELECT stage, steps FROM stages WHERE run_id=?", (run_id,)):
            if r["steps"]:
                self.steps[r["stage"]] = json.loads(r["steps"])

    def step(self, label: str, status: str = "running", detail: str = "", stage: str | None = None):
        """Sub-step inside a stage (shown as a row inside the stage box on the pipeline board)."""
        stage = stage or self.stage
        lst = self.steps.setdefault(stage, [])
        item = next((s for s in lst if s["label"] == label), None)
        now = db.now()
        if item is None:
            item = {"label": label, "status": status, "detail": detail, "started": now, "finished": None}
            lst.append(item)
        else:
            item["status"] = status
            if detail:
                item["detail"] = detail
        if status in ("done", "failed", "skipped"):
            item["finished"] = now
        db.update("stages", {"run_id": self.run_id, "stage": stage}, steps=json.dumps(lst))
        events.publish("step", run_id=self.run_id, stage=stage, steps=lst)

    def fail_open_steps(self, stage: str):
        for s in self.steps.get(stage, []):
            if s["status"] == "running":
                self.step(s["label"], "failed", stage=stage)

    def preview(self):
        events.publish("preview", run_id=self.run_id, stage=self.stage)

    def partial(self, stage: str, patch: dict):
        """Publish part of a stage's output before the stage finishes (the Studio animates from it)."""
        row = db.q1("SELECT output FROM stages WHERE run_id=? AND stage=?", (self.run_id, stage))
        out = json.loads(row["output"]) if row and row["output"] else {}
        out.update(patch)
        db.update("stages", {"run_id": self.run_id, "stage": stage}, output=json.dumps(out, default=str))
        events.publish("partial", run_id=self.run_id, stage=stage, patch=patch)

    def log(self, msg: str, level: str = "info"):
        db.insert("logs", run_id=self.run_id, ts=db.now(), level=level, stage=self.stage, msg=msg)
        events.publish("log", run_id=self.run_id, stage=self.stage, level=level, msg=msg)
        getattr(log, "warning" if level == "warn" else level if level in ("info", "error") else "info")(
            "[run %s][%s] %s", self.run_id, self.stage, msg)

    def progress(self, pct: int, note: str = ""):
        events.publish("progress", run_id=self.run_id, stage=self.stage, pct=pct, note=note)

    def begin(self, stage: str):
        self.stage = stage
        db.update("stages", {"run_id": self.run_id, "stage": stage}, status="running", started=db.now())
        db.update("runs", {"id": self.run_id}, current_stage=stage)
        events.publish("stage", run_id=self.run_id, stage=stage, status="running")

    def end(self, stage: str, output: dict, status: str = "done"):
        db.update("stages", {"run_id": self.run_id, "stage": stage}, status=status,
                  finished=db.now(), output=json.dumps(output, default=str))
        events.publish("stage", run_id=self.run_id, stage=stage, status=status, output=output)


def is_running() -> bool:
    return _run_lock.locked()


def _reels_today() -> int:
    start = dt.datetime.combine(dt.date.today(), dt.time()).timestamp()
    return db.q1("SELECT COUNT(*) n FROM reels WHERE created >= ? AND status != 'rejected'", (start,))["n"]


def start_run(trigger: str = "manual") -> int | None:
    """Kick off a run in the background. Returns run id, or None if one is already going."""
    if not _run_lock.acquire(blocking=False):
        return None
    run_id = db.insert("runs", started=db.now(), status="running", trigger=trigger, current_stage="trends")
    for s in STAGES:
        db.insert("stages", run_id=run_id, stage=s, status="pending")
    events.publish("run", run_id=run_id, status="running")
    threading.Thread(target=_run, args=(run_id,), daemon=True, name=f"run-{run_id}").start()
    return run_id


def _run(run_id: int):
    cfg = config.load()
    workdir = config.OUTPUT / f"run_{run_id:04d}"
    workdir.mkdir(parents=True, exist_ok=True)
    ctx = Ctx(run_id, cfg, workdir)
    try:
        # 1 ─ Trends
        ctx.begin("trends")
        tr = trends.run(ctx)
        if not tr["topics"]:
            raise RuntimeError("No usable topics found")
        ctx.end("trends", tr)

        # 2+3 ─ Script ⇄ Critic for each candidate topic; keep the best
        insights = critic.history_insights()
        candidates = []
        ctx.begin("script")
        db.update("stages", {"run_id": run_id, "stage": "critic"}, status="running", started=db.now())
        events.publish("stage", run_id=run_id, stage="critic", status="running")
        ctx.step("Load channel history", "done",
                 "cold start" if insights.get("cold_start") else f"{insights['published_with_metrics']} reels",
                 stage="critic")
        for ti, topic in enumerate(tr["topics"]):
            sc, fb, prev = None, None, None
            short = topic["topic"][:34]
            for rev in range(cfg["script"]["max_revisions"] + 1):
                label = f"T{ti + 1}{f' v{rev + 1}' if rev else ''} · {short}"
                ctx.stage = "script"
                ctx.step(label, "running", "writing…")
                ctx.progress(int(100 * ti / len(tr["topics"])), f"writing '{topic['topic']}' (draft {rev + 1})")
                sc, src = script.write(ctx, topic, feedback=fb, previous=prev)
                ctx.step(label, "done", f"{script.word_count(sc)} words · {src}")
                ctx.log(f"Draft {rev + 1} for '{topic['topic']}' via {src}: {sc['hook']}")
                ctx.stage = "critic"
                ctx.step(label, "running", "scoring…")
                review, csrc = critic.review(ctx, topic, sc, insights)
                ok = review["overall"] >= cfg["critic"]["min_score"] and review["verdict"] == "approve"
                ctx.step(label, "done" if ok else "failed" if review["verdict"] == "reject" else "skipped",
                         f"{review['overall']}/100 · {review['verdict']}")
                ctx.log(f"Critic ({csrc}) scored {review['overall']}/100 → {review['verdict']}"
                        f" · predicted {review['predicted_views']}")
                candidates.append({"topic": topic, "script": sc, "review": review, "revision": rev})
                ctx.partial("critic", {"drafts": _drafts(candidates)})
                if review["verdict"] == "reject":
                    break
                if review["overall"] >= cfg["critic"]["min_score"] and review["verdict"] == "approve":
                    break
                fb, prev = review["fixes"], sc
        best = max(candidates, key=lambda c: c["review"]["overall"])
        ctx.step("Pick winner", "done", f"{best['topic']['topic'][:30]} · {best['review']['overall']}", stage="critic")
        ctx.stage = "script"
        ctx.end("script", {"winner": best["script"], "topic": best["topic"],
                           "drafts": len(candidates)})
        ctx.stage = "critic"
        passed = best["review"]["overall"] >= cfg["critic"]["min_score"]
        ctx.end("critic", {"best": best["review"], "insights": insights, "drafts": _drafts(candidates),
                           "leaderboard": [{"topic": c["topic"]["topic"], "revision": c["revision"],
                                            "score": c["review"]["overall"], "verdict": c["review"]["verdict"]}
                                           for c in sorted(candidates, key=lambda c: -c["review"]["overall"])]})
        if not passed:
            ctx.log(f"Best script scored {best['review']['overall']} < {cfg['critic']['min_score']}; "
                    "run rejected so a weak reel never gets made", "warn")
            for s in ("video", "metadata", "upload"):
                ctx.end(s, {}, status="skipped")
            db.update("runs", {"id": run_id}, status="rejected", finished=db.now())
            events.publish("run", run_id=run_id, status="rejected")
            return
        ctx.log(f"Winner: '{best['topic']['topic']}' ({best['review']['overall']}/100)")
        topic, sc, review = best["topic"], best["script"], best["review"]

        # 4 ─ Video
        ctx.begin("video")
        vid = video.render(ctx, topic, sc, title=sc["hook_on_screen"])
        ctx.end("video", vid)

        # 5 ─ Metadata
        ctx.begin("metadata")
        meta = metadata.run(ctx, topic, sc, insights)
        ctx.end("metadata", meta)
        (workdir / "caption.txt").write_text(meta["full_caption"], encoding="utf-8")
        (workdir / "script.json").write_text(json.dumps({"topic": topic, "script": sc, "review": review,
                                                         "metadata": meta}, indent=2, ensure_ascii=False),
                                             encoding="utf-8")

        reel_id = db.insert(
            "reels", run_id=run_id, created=db.now(), topic=topic["topic"], category=topic.get("category"),
            hook=sc["hook"], hook_style=sc["hook_style"], script=json.dumps(sc, ensure_ascii=False),
            title=meta["title"], caption=meta["caption"], hashtags=" ".join(meta["hashtags"]),
            duration=vid["duration"], video_path=vid["video_path"], thumb_path=vid["thumb_path"],
            critic_score=review["overall"], predicted_views=review["predicted_views"], status="awaiting_approval")

        # 6 ─ Upload (or wait for approval)
        if cfg["upload"].get("auto_publish"):
            _do_upload(ctx, reel_id)
        else:
            ctx.stage = "upload"
            ctx.step("Human approval", "running", "waiting in Approval queue")
            db.update("stages", {"run_id": run_id, "stage": "upload"}, status="waiting")
            events.publish("stage", run_id=run_id, stage="upload", status="waiting")
            ctx.log("Reel ready — waiting in the Approval Queue for you to publish")
            db.update("runs", {"id": run_id}, status="awaiting_approval", finished=db.now())
            events.publish("run", run_id=run_id, status="awaiting_approval")
    except Exception as e:
        ctx.log(f"{type(e).__name__}: {e}", "error")
        log.debug(traceback.format_exc())
        ctx.fail_open_steps(ctx.stage)
        db.update("stages", {"run_id": run_id, "stage": ctx.stage}, status="failed", finished=db.now())
        db.update("runs", {"id": run_id}, status="failed", error=str(e)[:500], finished=db.now())
        events.publish("stage", run_id=run_id, stage=ctx.stage, status="failed")
        events.publish("run", run_id=run_id, status="failed")
    finally:
        _run_lock.release()


def _drafts(cands: list[dict]) -> list[dict]:
    return [{"topic": c["topic"]["topic"], "revision": c["revision"], "script": c["script"],
             "review": c["review"]} for c in cands]


def _do_upload(ctx: Ctx, reel_id: int):
    reel = db.q1("SELECT * FROM reels WHERE id=?", (reel_id,))
    with _upload_lock:
        ctx.begin("upload")
        ctx.step("Human approval", "done",
                 "auto-publish" if ctx.cfg["upload"].get("auto_publish") else "approved")
        db.update("reels", {"id": reel_id}, status="uploading")
        caption = f"{reel['caption']}\n.\n.\n{reel['hashtags']}"
        try:
            res = upload.upload(ctx, reel["video_path"], caption)
            db.update("reels", {"id": reel_id}, status="published", published_at=db.now())
            ctx.end("upload", res)
            db.update("runs", {"id": ctx.run_id}, status="published", finished=db.now())
            events.publish("run", run_id=ctx.run_id, status="published")
            ctx.log("Published to Instagram 🎉")
        except Exception as e:
            ctx.fail_open_steps("upload")
            db.update("reels", {"id": reel_id}, status="failed")
            ctx.log(f"Upload failed: {e}", "error")
            ctx.end("upload", {"error": str(e)}, status="failed")
            db.update("runs", {"id": ctx.run_id}, status="failed", error=f"upload: {e}"[:500])
            events.publish("run", run_id=ctx.run_id, status="failed")


def approve(reel_id: int, caption: str | None = None, hashtags: str | None = None) -> bool:
    reel = db.q1("SELECT * FROM reels WHERE id=?", (reel_id,))
    if not reel or reel["status"] not in ("awaiting_approval", "failed"):
        return False
    if caption is not None:
        db.update("reels", {"id": reel_id}, caption=caption)
    if hashtags is not None:
        db.update("reels", {"id": reel_id}, hashtags=hashtags)
    cfg = config.load()
    ctx = Ctx(reel["run_id"], cfg, Path(reel["video_path"]).parent)
    threading.Thread(target=_do_upload, args=(ctx, reel_id), daemon=True).start()
    return True


def reject(reel_id: int):
    reel = db.q1("SELECT * FROM reels WHERE id=?", (reel_id,))
    if reel:
        Ctx(reel["run_id"], config.load(), Path(reel["video_path"]).parent).step(
            "Human approval", "failed", "rejected by you", stage="upload")
        db.update("reels", {"id": reel_id}, status="rejected")
        db.update("stages", {"run_id": reel["run_id"], "stage": "upload"}, status="skipped")
        db.update("runs", {"id": reel["run_id"]}, status="rejected")
        events.publish("run", run_id=reel["run_id"], status="rejected")


# ───────────────────────────── scheduler

def _scheduler_loop():
    last = 0.0
    while True:
        time.sleep(30)
        try:
            cfg = config.load()["scheduler"]
            if not cfg.get("enabled"):
                continue
            if time.time() - last < cfg["every_hours"] * 3600:
                continue
            if _reels_today() >= cfg["max_reels_per_day"]:
                continue
            if start_run("scheduler"):
                last = time.time()
        except Exception as e:
            log.error("scheduler: %s", e)


def next_scheduled() -> float | None:
    cfg = config.load()["scheduler"]
    if not cfg.get("enabled"):
        return None
    r = db.q1("SELECT started FROM runs WHERE trigger='scheduler' ORDER BY id DESC LIMIT 1")
    base = r["started"] if r else time.time()
    return base + cfg["every_hours"] * 3600


def start_scheduler():
    threading.Thread(target=_scheduler_loop, daemon=True, name="scheduler").start()
