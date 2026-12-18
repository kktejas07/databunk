import json, httpx
s = json.load(open("/tmp/e2e/setup.json")); h = {"Authorization": f"Bearer {s['token']}"}; c = httpx.Client(timeout=30)
for step in ("analyze", "approve", "start"):
    r = c.post(f"{s['base']}/jobs/{s['job']}/{step}", headers=h); assert r.status_code == 200, (step, r.text)
    if step == "analyze": print("analysis:", {k: v for k, v in r.json()["summary"].items() if k in ("scanned", "transfer", "skip", "junk")})
