from playwright.sync_api import sync_playwright
R="https://github.com/Ravindu-VS/iot-aggregation-platform"
U=[("repo",R,1440,900),("repo_full",R,1440,3400),("run",R+"/actions/runs/49754741384",1440,900),("actions",R+"/actions/workflows/ci.yml",1440,900),("run_tall",R+"/actions/runs/49754741384",1440,1800),("job",R+"/actions/runs/49754741384/job/153275288274",1440,1300)]
import os; os.makedirs("out",exist_ok=True)
with sync_playwright() as p:
    b=p.chromium.launch()
    for n,u,w,h in U:
        c=b.new_context(viewport={"width":w,"height":h},device_scale_factor=2,color_scheme="dark"); pg=c.new_page()
        try: pg.goto(u); pg.wait_for_timeout(7000); pg.screenshot(path=f"out/{n}.jpg",type="jpeg",quality=92)
        except Exception as e: print(n,e)
        c.close()
    b.close()
