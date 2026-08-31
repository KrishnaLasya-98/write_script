import os, json, urllib.request
from pathlib import Path
from collections import defaultdict

env_path = Path(r"D:\video_pipeline\write_script\.env")
key = None
for line in env_path.read_text().splitlines():
    if line.startswith("MODELSLAB_API_KEY="***",1)[1].strip()
if not key:
    raise SystemExit("MODELSLAB_API_KEY not found in .env")

url = "https://modelslab.com/mcp/v7"
def hdrs(sid=None):
    h = {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
         "Accept": "application/json, text/event-stream"}
    if sid: h["mcp-session-id"] = sid
    return h

init = json.dumps({"jsonrpc":"2.0","id":1,"method":"initialize",
    "params":{"protocolVersion":"2024-11-05","capabilities":{},
 "clientInfo":{"name":"probe","version":"1.0"}}}).encode()
r = urllib.request.urlopen(urllib.request.Request(url, data=init, headers=hdrs(), method="POST"), timeout=15)
sid = r.headers.get("mcp-session-id")
r.read()

body = json.dumps({"jsonrpc":"2.0","id":2,"method":"tools/call",
    "params":{"name":"list-models","arguments":{"limit":500}}}).encode()
r = urllib.request.urlopen(urllib.request.Request(url, data=body, headers=hdrs(sid), method="POST"), timeout=30)
data = json.loads(r.read())
text = data["result"]["content"][0]["text"]
parsed = json.loads(text)
models = parsed if isinstance(parsed, list) else parsed.get("models") or parsed.get("data") or []

by_cat = defaultdict(list)
for m in models:
    cat = m.get("category") or m.get("feature") or m.get("type") or "unknown"
    by_cat[cat].append(m.get("id") or m.get("name") or m.get("model_id") or str(m))

print(f"TOTAL: {len(models)} models")
for cat, ids in sorted(by_cat.items()):
    print(f"\n[{cat}] {len(ids)}")
    for mid in ids[:30]:
        print(f"  - {mid}")
    if len(ids) > 30:
        print(f"  ... +{len(ids)-30} more")
