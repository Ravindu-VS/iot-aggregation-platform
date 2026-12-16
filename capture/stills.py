import os, base64
from playwright.sync_api import sync_playwright
G = "http://localhost:3000"; H = {"Authorization": "Basic " + base64.b64encode(f"admin:{os.environ['GF']}".encode()).decode()}
import json, urllib.parse
def explore(q):
    pane = {"a": {"datasource": "loki", "queries": [{"refId": "A", "expr": q, "datasource": {"type": "loki", "uid": "loki"}, "editorMode": "code"}], "range": {"from": "now-15m", "to": "now"}}}
    return G + "/explore?schemaVersion=1&orgId=1&panes=" + urllib.parse.quote(json.dumps(pane))
S = [("grafana", G + "/d/iot-platform?kiosk&from=now-15m&to=now&theme=dark", 1600, 1480, H, 0),
     ("loki", explore('{service=~"api|worker"} | json | __error__=""'), 1600, 900, H, 0),
     ("prom_targets", "http://localhost:9090/targets", 1600, 900, {}, 0), ("prom_alerts", "http://localhost:9090/alerts", 1600, 900, {}, 0),
     ("alertmanager", "http://localhost:9093/#/alerts", 1600, 900, {}, 0),
     ("dash_top", "http://localhost:8080/", 1600, 900, {}, 0), ("dash_full", "http://localhost:8080/", 1600, 3200, {}, 0)]
tag = os.environ.get("TAGN", "")
with sync_playwright() as p:
    b = p.chromium.launch()
    for name, url, w, h, hd, _ in S:
        c = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2, color_scheme="dark", extra_http_headers=hd)
        pg = c.new_page()
        try: pg.goto(url); pg.wait_for_timeout(9000); pg.screenshot(path=f"out/{name}{tag}.jpg", type="jpeg", quality=92); print(name)
        except Exception as e: print("FAIL", name, e)
        c.close()
    c = b.new_context(viewport={"width": 1600, "height": 900}, device_scale_factor=2); pg = c.new_page()
    try:
        pg.goto("http://localhost:15672/"); pg.fill("input[name=username]", os.environ["RU"]); pg.fill("input[name=password]", os.environ["RP"]); pg.keyboard.press("Enter")
        pg.wait_for_timeout(5000); pg.screenshot(path=f"out/rabbit{tag}.jpg", type="jpeg", quality=92); pg.goto("http://localhost:15672/#/queues"); pg.wait_for_timeout(5000); pg.screenshot(path=f"out/rabbitq{tag}.jpg", type="jpeg", quality=92)
    except Exception as e: print("FAIL rabbit", e)
    b.close()
