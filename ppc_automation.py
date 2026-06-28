#!/usr/bin/env python3
"""
PPC shortlink gate chain resolver.
Uses desktop-skill DOMEngine automaton + PPC-specific gate handling.

Usage:
  python3 ppc_automation.py [URL] [--headed]

Observed flow (vplink.in/UbpV2D):
  vplink.in → whatsgrouphub (popup + bottom Continue)
  → krishitalk × N (bottom Continue × N)
  → vplink.in gate (Get Link → new tab = destination)
"""

import sys, os, json
from urllib.parse import urlparse
from datetime import datetime

sys.path.insert(0, os.path.expanduser("~/.local/share/desktop-skill/lib"))
from dom_engine import DOMEngine

import asyncio

# ── Additional selectors ────────────────────────────────────────────────────

GATE_SELECTORS = [
    ("#btn6",                 "verify (btn6)"),
    ("#btn7",                 "continue (btn7)"),
    ("#tp-snp2",              "continue (tp-snp2)"),
    ("#cross-snp2",           "continue (cross-snp2)"),
    ("#get-link",             "get link (id)"),
    ("#gt-link",              "get link (gt)"),
    ("a:has-text('Get Link')", "get link (a)"),
    ("button:has-text('Get Link')", "get link (button)"),
    ("a:has-text('GET LINK')", "get link caps (a)"),
    ("button:has-text('GET LINK')", "get link caps (button)"),
    ("a:has-text('CONTINUE')", "continue caps (a)"),
    ("button:has-text('CONTINUE')", "continue caps (button)"),
    ("a:has-text('Continue')", "continue title (a)"),
    ("button:has-text('Continue')", "continue title (button)"),
    ("a:has-text('Proceed')",  "proceed (a)"),
    ("button:has-text('Proceed')", "proceed (button)"),
    ("a:has-text('Skip')",     "skip ad (a)"),
    ("button:has-text('Skip')", "skip ad (button)"),
    ("#skip-btn",              "skip btn id"),
    (".skip-button",           "skip button class"),
    (".get-link",              "get link class"),
    ("[onclick*='getlink']",   "onclick getlink"),
    ("[onclick*='redirect']",  "onclick redirect"),
]

GAD_IFRAME_SELECTORS = [
    "#gcont iframe", "#gcont img", "#gcont a",
    ".gad iframe", ".gad img", ".gad a",
    "iframe[src*='ad']",
    "ins.adsbygoogle", ".adsbygoogle",
]

GATE_KEYWORDS = [
    "get link", "continue", "your link", "seconds",
    "skip", "almost ready"
]

# ── PPC Resolver ────────────────────────────────────────────────────────────

class PPCResolver:

    def __init__(self, headless=True, viewport=(1280, 720), outdir="/tmp/ppc_trace"):
        self.engine = DOMEngine(headless=headless, viewport=viewport)
        self.outdir = outdir
        self._start_time = None
        os.makedirs(outdir, exist_ok=True)

    def _log(self, msg):
        ts = datetime.now().strftime("%H:%M:%S")
        elapsed = ""
        if self._start_time:
            secs = int((datetime.now() - self._start_time).total_seconds())
            elapsed = f" [{secs}s]"
        print(f"{ts}{elapsed} {msg}", flush=True)

    async def handle_gcont(self):
        has = await self.engine.page.evaluate("""() => {
            const gc = document.getElementById('gcont');
            return gc && gc.offsetParent !== null;
        }""")
        if not has:
            return False
        self._log("  #gcont overlay — clicking ad iframes")
        clicked = False
        for sel in GAD_IFRAME_SELECTORS:
            try:
                els = await self.engine.page.query_selector_all(sel)
                for el in els:
                    bb = await el.bounding_box()
                    if bb and bb["width"] > 20 and bb["height"] > 20:
                        await el.click(force=True, timeout=3000)
                        clicked = True
                        await asyncio.sleep(1)
            except:
                continue
        if clicked:
            self._log("  Waiting 20s after gcont click...")
            await asyncio.sleep(20)
            return True
        return False

    async def wait_for_gate_button(self, timeout=60):
        for sec in range(timeout):
            for sel, name in GATE_SELECTORS:
                try:
                    el = await self.engine.page.query_selector(sel)
                    if not el:
                        continue
                    bb = await el.bounding_box()
                    if bb and bb["width"] > 0 and bb["y"] > 30:
                        self._log(f"  [{name}] at t={sec}s")
                        await el.click(force=True, timeout=5000)
                        await asyncio.sleep(3)
                        return {"success": True, "name": name}
                except:
                    continue
            js = await self.engine.js_click_text(
                r'CONTINUE|Get.?Link|continue|Proceed|GET LINK|Verify|VERIFY'
            )
            if js["success"]:
                await asyncio.sleep(3)
                return {"success": True, "name": f"js:{js['text'][:30]}"}
            await asyncio.sleep(1)
        return {"success": False}

    async def handle_gate_page(self):
        if self.engine._destination_url:
            self._log(f"  ★ New tab: {self.engine._destination_url}")
            return {"destination": self.engine._destination_url}
        if await self.handle_gcont():
            r = await self.wait_for_gate_button()
            if r["success"]:
                return r
        self._log("  Gate page — polling for buttons...")
        for sec in range(60):
            for sel, name in GATE_SELECTORS:
                try:
                    el = await self.engine.page.query_selector(sel)
                    if not el:
                        continue
                    bb = await el.bounding_box()
                    if bb and bb["width"] > 0:
                        self._log(f"  [{name}] at t={sec}s")
                        await el.click(force=True, timeout=5000)
                        await asyncio.sleep(5)
                        if self.engine._destination_url:
                            self._log(f"  ★ New tab: {self.engine._destination_url}")
                            return {"destination": self.engine._destination_url}
                        return {"success": True}
                except:
                    continue
            js = await self.engine.js_click_text(
                r'CONTINUE|Get.?Link|continue|Proceed|GET LINK|Verify|VERIFY|Download|download'
            )
            if js["success"]:
                await asyncio.sleep(3)
                if self.engine._destination_url:
                    self._log(f"  ★ New tab: {self.engine._destination_url}")
                    return {"destination": self.engine._destination_url}
                return {"success": True}
            await asyncio.sleep(1)
        return {"success": False}

    async def handle_content_page(self, text_len):
        btn = await self.engine.page.query_selector("#continueBtn")
        if btn:
            bb = await btn.bounding_box()
            if bb and bb["width"] > 0:
                self._log("  Popup #continueBtn — clicking")
                await btn.click(force=True, timeout=5000)
                await asyncio.sleep(3)
                self._log("  Waiting 25s for popup timer...")
                await asyncio.sleep(25)
        self._log("  Searching for bottom Continue button...")
        r = await self.engine.find_and_click()
        if not r["success"]:
            self._log("  JS text fallback...")
            r = await self.engine.js_click_text(
                r'CONTINUE|Get.?Link|continue|Proceed|GET LINK|Verify|VERIFY'
            )
        if r["success"]:
            self._log(f'  Clicked: {r.get("element") or r.get("text")}')
        else:
            self._log("  No button found")
            if text_len > 200:
                return {"destination": self.engine.page.url}
        return r

    async def trace(self, url, max_pages=60):
        self._start_time = datetime.now()
        self._log(f"Target: {url}")
        dest_url = None

        await self.engine.start()
        await self.engine.navigate(url)

        try:
            await self.engine.page.evaluate("""() => {
                const v = "insurance,online_colleges,study_abroad,finance,loan";
                document.cookie = "adcadg="+v+"; path=/; max-age=3600";
                document.cookie = "eonudb="+v+"; path=/; max-age=3600";
            }""")
        except:
            pass

        for pg in range(1, max_pages + 1):
            await asyncio.sleep(2)
            text_len = await self.engine.get_text_length()
            text = await self.engine.get_text()
            elements = await self.engine.scan_dom()
            host = urlparse(self.engine.page.url).hostname or ""

            self._log(f"\n--- PAGE {pg}: {self.engine.page.url} ({text_len}c, {len(elements)}el) ---")

            first = (text.strip().split('\n')[0][:80] if text.strip() else '(empty)')
            self._log(f'  {first}')
            for el in elements[:3]:
                self._log(f'  [{el["tag"]}#{el["id"]}] "{el["text"][:40]}" @y={el["y"]}')

            ptype = await self.engine.get_page_type()
            self._log(f'  Type: {ptype}')

            # Screenshot
            try:
                await self.engine.screenshot(f"{self.outdir}/page{pg}.png")
            except:
                pass

            # Destination checks
            if text_len < 50 and pg > 1:
                self._log("  Very short page — destination")
                dest_url = self.engine.page.url
                break

            gate_domains = {"vplink.in", "whatsgrouphub.com", "krishitalk.com",
                           "crimejasoos.in", "onlinewish.in"}
            if pg > 1 and text_len > 200 and host not in gate_domains:
                tl = text.lower()
                if not any(k in tl for k in GATE_KEYWORDS):
                    self._log("  No gate keywords — destination")
                    dest_url = self.engine.page.url
                    break

            if self.engine._destination_url:
                dest_url = self.engine._destination_url
                break

            if ptype in ("gate", "gate_action"):
                r = await self.handle_gate_page()
                if r.get("destination"):
                    dest_url = r["destination"]
                    break
                if not r.get("success"):
                    self._log("  Gate handling: nothing found, checking destination")
                    if text_len > 200 and host not in gate_domains:
                        dest_url = self.engine.page.url
                        break
                    continue
                self._log(f"  → {self.engine.page.url}")
                continue

            elif ptype in ("content", "content_action"):
                r = await self.handle_content_page(text_len)
                if r.get("destination"):
                    dest_url = r["destination"]
                    break
                if not r.get("success"):
                    self._log("  Content handling: nothing found, checking destination")
                    if text_len > 200 and host not in gate_domains:
                        dest_url = self.engine.page.url
                        break
                    continue
            else:
                await asyncio.sleep(5)
                continue

            if self.engine._destination_url:
                dest_url = self.engine._destination_url
                break

        final = dest_url or self.engine.page.url
        elapsed = int((datetime.now() - self._start_time).total_seconds())
        self._log(f"\n{'=' * 60}")
        self._log(f"DESTINATION ({elapsed}s): {final}")
        self._log(f"{'=' * 60}")

        with open(f"{self.outdir}/result.json", "w") as f:
            json.dump({"destination": final, "elapsed_sec": elapsed,
                       "pages": pg}, f, indent=2)
        return final


async def main(url="https://vplink.in/UbpV2D", headless=True, outdir="/tmp/ppc_trace"):
    resolver = PPCResolver(headless=headless, outdir=outdir)
    try:
        return await resolver.trace(url)
    finally:
        try:
            await resolver.engine.browser.close()
        except:
            pass
        await asyncio.sleep(1)


def cli():
    import argparse
    p = argparse.ArgumentParser(description="PPC gate chain resolver")
    p.add_argument("url", nargs="?", default="https://vplink.in/UbpV2D")
    p.add_argument("--headed", action="store_true")
    p.add_argument("--outdir", default="/tmp/ppc_trace")
    args = p.parse_args()
    dest = asyncio.run(main(args.url, not args.headed, args.outdir))
    print(f"\n{dest}")


if __name__ == "__main__":
    cli()
