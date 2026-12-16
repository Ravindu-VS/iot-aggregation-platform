"""Films one page while the stack runs. usage: film.py <name> <url> <width> <height> <scale> <seconds> <fps> [scrollY]"""
import os, subprocess, sys, time, json
from playwright.sync_api import sync_playwright
name, url, w, h, sc, secs, fps = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), float(sys.argv[5]), float(sys.argv[6]), float(sys.argv[7])
sy = int(sys.argv[8]) if len(sys.argv) > 8 else 0
auth = {"username": "admin", "password": os.environ["GF"]} if ":3000" in url else None
os.makedirs(f"out/{name}", exist_ok=True)
with sync_playwright() as p:
    b = p.chromium.launch(); c = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=sc, color_scheme="dark", extra_http_headers={"Authorization": "Basic " + __import__("base64").b64encode(f"admin:{os.environ['GF']}".encode()).decode()} if auth else {})
    pg = c.new_page(); pg.goto(url); pg.wait_for_timeout(9000)
    if sy: pg.evaluate(f"document.documentElement.style.scrollBehavior='auto';scrollTo(0,{sy})"); pg.wait_for_timeout(1500)
    log = []; n = 0; end = time.time() + secs
    while time.time() < end:
        t = time.time(); pg.screenshot(path=f"out/{name}/{n:04d}.jpg", type="jpeg", quality=90); log.append(t); n += 1
        time.sleep(max(0, 1 / fps - (time.time() - t)))
    json.dump(log, open(f"out/{name}.json", "w")); b.close()
print(name, n)
