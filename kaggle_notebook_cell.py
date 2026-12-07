import json
import os
import re
import shutil
import subprocess
import time
import urllib.request

MODEL = "qwen2.5-coder:14b"

if not shutil.which("ollama"):
    subprocess.run("curl -fsSL https://ollama.com/install.sh | sh", shell=True, check=True)

if not shutil.which("cloudflared"):
    subprocess.run(
        "curl -fsSL https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64"
        " -o /usr/local/bin/cloudflared && chmod +x /usr/local/bin/cloudflared",
        shell=True,
        check=True,
    )

subprocess.run(["pkill", "-f", "ollama serve"], check=False)
subprocess.run(["pkill", "-f", "cloudflared"], check=False)
time.sleep(2)

env = os.environ.copy()
env["OLLAMA_HOST"] = "0.0.0.0:11434"
env["OLLAMA_ORIGINS"] = "*"
env["OLLAMA_KEEP_ALIVE"] = "-1"

ollama_log = open("/tmp/ollama.log", "w")
subprocess.Popen(["ollama", "serve"], env=env, stdout=ollama_log, stderr=subprocess.STDOUT)

for _ in range(30):
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=3) as r:
            if r.status == 200:
                break
    except Exception:
        time.sleep(1)
else:
    raise RuntimeError("Ollama failed to start. Check /tmp/ollama.log")

subprocess.run(["ollama", "pull", MODEL], check=True)

warm_req = urllib.request.Request(
    "http://127.0.0.1:11434/api/generate",
    data=json.dumps({"model": MODEL, "prompt": "ok", "stream": False, "keep_alive": -1}).encode(),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(warm_req, timeout=300) as r:
    r.read()

cf_log = open("/tmp/cloudflared.log", "w")
subprocess.Popen(
    [
        "cloudflared",
        "tunnel",
        "--url",
        "http://127.0.0.1:11434",
        "--http-host-header=localhost:11434",
    ],
    stdout=cf_log,
    stderr=subprocess.STDOUT,
)

tunnel_url = None
for _ in range(30):
    time.sleep(1)
    m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", open("/tmp/cloudflared.log").read())
    if m:
        tunnel_url = m.group(0)
        break

if not tunnel_url:
    raise RuntimeError("Could not get trycloudflare URL. Check /tmp/cloudflared.log")

verified = False
for _ in range(10):
    try:
        req = urllib.request.Request(f"{tunnel_url}/api/tags", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as r:
            if r.status == 200:
                verified = True
                break
    except Exception:
        time.sleep(2)

print("=" * 65)
print("TUNNEL URL:  ", tunnel_url)
print("TUNNEL CHECK:", "200 OK" if verified else "Not ready yet — retry in 10s")
print("=" * 65)
print("\nWindows PowerShell — interactive chat:")
print(f'$env:PYTHONUTF8 = "1"; python .\\mcp_chat.py {tunnel_url}')
print("\nWindows PowerShell — auto solver:")
print(
    f'$env:PYTHONUTF8 = "1"; python -u .\\kaggle_solver.py {tunnel_url}'
    ' 2>&1 | ForEach-Object { "$_" } | Tee-Object -FilePath kaggle_solve.log -Append'
)
