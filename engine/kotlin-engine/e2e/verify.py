import json, hashlib, os, httpx
s = json.load(open("/tmp/e2e/setup.json")); h = {"Authorization": f"Bearer {s['token']}"}; c = httpx.Client(timeout=30)
fin = c.post(f"{s['base']}/jobs/{s['job']}/finish", headers=h).json(); print("finish:", fin["status"], fin.get("failed_files"))
rep = c.get(f"{s['base']}/jobs/{s['job']}/report", headers=h).json()
print("report verified:", rep["totals"]["verified"], "failed:", rep["totals"].get("failed", 0), "audit ok:", rep["audit"]["ok"])
bad = 0
skipped = {f['path'] for f in c.get(f"{s['base']}/jobs/{s['job']}/plan?decision=skip&limit=500", headers=h).json()['files']}
print('skipped by policy:', sorted(skipped))
for root, _, names in os.walk(s["src"]):
    for n in names:
        a = os.path.join(root, n)
        if a.replace(s['src'], '') in skipped: continue
        b = a.replace(s["src"], s["dst"])
        same = os.path.exists(b) and hashlib.sha256(open(a, "rb").read()).digest() == hashlib.sha256(open(b, "rb").read()).digest()
        print(("OK  " if same else "DIFF"), a.replace(s["src"], "")); bad += not same
assert fin["status"] == "completed" and bad == 0 and rep["audit"]["ok"], "E2E FAILED"
print("E2E PASSED")
