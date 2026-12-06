"""Stage 6 — Instagram upload by driving a real browser on this laptop (Playwright).

How it works
  * Uses a persistent Chromium profile in data/browser_profile, so you log in to Instagram
    ONCE, by hand, in the window this opens. The pipeline never sees or types your password.
  * Then it clicks through instagram.com exactly like a person would: Create -> Post ->
    select file -> 9:16 crop -> Next -> Next -> caption -> Share, screenshotting each step
    so the dashboard can show what happened.
  * Instagram changes its UI often, so every step tries several selectors; if one breaks,
    the failing screenshot in output/run_*/ shows where.
"""
from __future__ import annotations

import re
import time
from pathlib import Path

from .. import config

PROFILE = config.DATA / "browser_profile"


class UploadError(RuntimeError):
    pass


def _first_visible(page, locators, timeout=8000):
    """Return the first locator (from a list of candidates) that becomes visible."""
    deadline = time.time() + timeout / 1000
    while time.time() < deadline:
        for loc in locators:
            try:
                if loc.count() and loc.first.is_visible():
                    return loc.first
            except Exception:
                pass
        page.wait_for_timeout(250)
    return None


def _dismiss_popups(page):
    for name in ("Not now", "Not Now", "Decline optional cookies", "Only allow essential cookies"):
        try:
            b = page.get_by_role("button", name=name)
            if b.count() and b.first.is_visible():
                b.first.click()
                page.wait_for_timeout(500)
        except Exception:
            pass


def _logged_in(page) -> bool:
    return _first_visible(page, [page.locator('svg[aria-label="New post"]'),
                                 page.locator('svg[aria-label="Home"]')], timeout=4000) is not None


def ensure_login(ctx, page, wait_s: int):
    page.goto("https://www.instagram.com/", wait_until="domcontentloaded")
    page.wait_for_timeout(2500)
    _dismiss_popups(page)
    if _logged_in(page):
        return
    ctx.log(f"Not logged in. Please log in to Instagram in the opened browser window "
            f"(waiting up to {wait_s}s). Your session will be remembered.", "warn")
    ctx.progress(0, "waiting for you to log in to Instagram in the browser window")
    deadline = time.time() + wait_s
    while time.time() < deadline:
        page.wait_for_timeout(3000)
        try:
            if "accounts/login" not in page.url and _logged_in(page):
                ctx.log("Login detected — session saved for next time")
                _dismiss_popups(page)
                return
        except Exception:
            pass
    raise UploadError("Timed out waiting for Instagram login")


def upload(ctx, video_path: str, caption: str) -> dict:
    from playwright.sync_api import sync_playwright

    ucfg = ctx.cfg["upload"]
    shots: list[str] = []
    step = [0]

    def snap(page, label):
        step[0] += 1
        p = Path(ctx.workdir) / f"upload_{step[0]:02d}_{label}.png"
        try:
            page.screenshot(path=str(p))
            shots.append(str(p))
        except Exception:
            pass
        ctx.progress(min(95, step[0] * 11), label.replace("_", " "))

    with sync_playwright() as pw:
        browser = pw.chromium.launch_persistent_context(
            str(PROFILE), headless=ucfg.get("headless", False),
            viewport={"width": 1280, "height": 900}, locale="en-US",
            args=["--disable-blink-features=AutomationControlled"])
        page = browser.pages[0] if browser.pages else browser.new_page()
        ctx.step("Open browser", "done", "persistent profile")
        cur = ["Login check"]

        def st(label, detail=""):
            if cur[0] != label:
                ctx.step(cur[0], "done")
            cur[0] = label
            ctx.step(label, "running", detail)

        try:
            ctx.step("Login check", "running")
            ensure_login(ctx, page, ucfg.get("login_wait_seconds", 300))
            snap(page, "logged_in")
            st("Create post")

            # 1. Create
            create = _first_visible(page, [
                page.locator('svg[aria-label="New post"]').locator("xpath=ancestor::*[self::a or @role='link' or @role='button'][1]"),
                page.get_by_role("link", name=re.compile(r"^(Create|New post)$", re.I)),
            ])
            if not create:
                raise UploadError("Could not find the Create / New post button")
            create.click()
            page.wait_for_timeout(1200)

            # 2. Some accounts get a sub-menu (Post / Live / AI)
            post_item = _first_visible(page, [
                page.locator('svg[aria-label="Post"]').locator("xpath=ancestor::*[self::a or @role='link' or @role='button'][1]"),
                page.get_by_role("link", name=re.compile(r"^Post$", re.I)),
                page.get_by_text(re.compile(r"^Post$")),
            ], timeout=3000)
            if post_item:
                post_item.click()
                page.wait_for_timeout(1200)
            snap(page, "create_dialog")

            # 3. File chooser
            st("Select video")
            file_input = page.locator('div[role="dialog"] input[type="file"], form input[type="file"]')
            if not file_input.count():
                file_input = page.locator('input[type="file"]')
            if not file_input.count():
                raise UploadError("Upload file input not found in the Create dialog")
            file_input.first.set_input_files(video_path)
            ctx.log("Video selected, waiting for Instagram to process it")
            page.wait_for_timeout(4000)

            ok = _first_visible(page, [page.get_by_role("button", name="OK")], timeout=4000)
            if ok:  # "Video posts are now shared as reels"
                ok.click()
                page.wait_for_timeout(800)

            # 4. Crop -> Original / 9:16
            st("Crop 9:16 & Next")
            crop = _first_visible(page, [page.locator('svg[aria-label="Select crop"]').locator("xpath=ancestor::*[@role='button' or self::button][1]")], timeout=5000)
            if crop:
                crop.click()
                page.wait_for_timeout(600)
                opt = _first_visible(page, [page.get_by_text("9:16", exact=True), page.get_by_text("Original", exact=True)], timeout=3000)
                if opt:
                    opt.click()
                    page.wait_for_timeout(600)
            snap(page, "cropped")

            # 5. Next (crop) -> Next (edit)
            for i in range(2):
                nxt = _first_visible(page, [page.get_by_role("button", name="Next"),
                                            page.locator('div[role="dialog"] div[role="button"]:has-text("Next")')], timeout=15000)
                if not nxt:
                    raise UploadError(f"'Next' button #{i + 1} not found")
                nxt.click()
                page.wait_for_timeout(2500)
            snap(page, "caption_screen")

            # 6. Caption
            st("Write caption")
            box = _first_visible(page, [page.locator('div[aria-label="Write a caption..."]'),
                                        page.locator('div[role="dialog"] div[contenteditable="true"]')], timeout=10000)
            if not box:
                raise UploadError("Caption box not found")
            box.click()
            for i, line in enumerate(caption[:2200].split("\n")):
                if i:
                    page.keyboard.press("Enter")
                if line:
                    page.keyboard.insert_text(line)
            page.wait_for_timeout(800)
            snap(page, "caption_filled")

            # 7. Share
            st("Share & confirm")
            share = _first_visible(page, [page.get_by_role("button", name="Share"),
                                          page.locator('div[role="dialog"] div[role="button"]:has-text("Share")')], timeout=10000)
            if not share:
                raise UploadError("'Share' button not found")
            share.click()
            ctx.log("Share clicked — waiting for Instagram to finish uploading")

            done = _first_visible(page, [page.get_by_text(re.compile(r"(reel|post) has been shared", re.I)),
                                         page.get_by_text(re.compile(r"^Reel shared", re.I))],
                                  timeout=300_000)
            snap(page, "shared" if done else "share_timeout")
            if not done:
                raise UploadError("Instagram did not confirm the share within 5 minutes")
            ctx.step("Share & confirm", "done", "published")
            ctx.progress(100, "published")
            return {"published": True, "screenshots": shots}
        except Exception as e:
            snap(page, "error")
            raise UploadError(f"{e}") from e
        finally:
            page.wait_for_timeout(1500)
            browser.close()


def open_login_browser(wait_s: int = 600):
    """Opens the persistent profile so the user can log in ahead of time (dashboard button)."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        b = pw.chromium.launch_persistent_context(str(PROFILE), headless=False,
                                                  viewport={"width": 1280, "height": 900}, locale="en-US")
        page = b.pages[0] if b.pages else b.new_page()
        page.goto("https://www.instagram.com/accounts/login/")
        deadline = time.time() + wait_s
        while time.time() < deadline:
            page.wait_for_timeout(3000)
            try:
                if "accounts/login" not in page.url and _logged_in(page):
                    page.wait_for_timeout(2000)
                    break
            except Exception:
                break
        b.close()
