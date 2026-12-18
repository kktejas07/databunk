"""Creates files, then drives the backend to the 'transferring' state. Writes setup.json for the Kotlin run."""
import hashlib, json, os, random, shutil, httpx
B = "http://127.0.0.1:8765/api"
root = "/tmp/e2e"
shutil.rmtree(root, ignore_errors=True)
os.makedirs(f"{root}/src/DCIM"); os.makedirs(f"{root}/src/Docs"); os.makedirs(f"{root}/dst")
rnd = random.Random(7)
files = {"/DCIM/big.bin": 25 * 1024 * 1024 + 123, "/DCIM/photo.jpg": 3 * 1024 * 1024, "/Docs/notes.txt": 5000,
         "/Docs/exact.bin": 2 * 1024 * 1024, "/Docs/empty.txt": 0}
manifest = []
for p, n in files.items():
    data = rnd.randbytes(n)
    open(f"{root}/src{p}", "wb").write(data)
    manifest.append({"path": p, "size": n, "sha256": hashlib.sha256(data).hexdigest()})
c = httpx.Client(timeout=30)
tok = c.post(f"{B}/auth/register", json={"email": "e2e@x.test", "password": "correct-horse-battery", "name": "E2E", "org_name": "E2E"}).json()["access_token"]
h = {"Authorization": f"Bearer {tok}"}
dev = lambda n: c.post(f"{B}/devices", headers=h, json={"name": n, "platform": "android", "storage_total": 10**12, "storage_free": 10**11}).json()["id"]
src, dst = dev("Old"), dev("New")
code = c.post(f"{B}/pairings", headers=h, json={"source_device_id": src}).json()["code"]
assert c.post(f"{B}/pairings/claim", headers=h, json={"code": code, "target_device_id": dst}).status_code == 200
job = c.post(f"{B}/jobs", headers=h, json={"source_device_id": src, "target_type": "device", "target_device_id": dst,
                                          "transport": "wifi_direct", "chunk_size": 1024 * 1024}).json()["id"]
import sys
if "--no-manifest" not in sys.argv:
    r = c.post(f"{B}/jobs/{job}/manifest", headers=h, json={"files": manifest, "final": True}); assert r.status_code == 200, r.text
    for step in ("analyze", "approve", "start"):
        r = c.post(f"{B}/jobs/{job}/{step}", headers=h); assert r.status_code == 200, (step, r.text)
json.dump({"base": B, "token": tok, "job": job, "src": f"{root}/src", "dst": f"{root}/dst", "src_device": src, "dst_device": dst, "chunk": 1024 * 1024}, open(f"{root}/setup.json", "w"))
print("ready", job)
