import asyncio
import json
import os
import random
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

os.environ.setdefault("PYTHONUTF8", "1")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

MODEL = "qwen2.5-coder:14b"
DELAY_SECONDS = 15
MAX_ATTEMPTS = 2
BACKOFF_ON_BLOCK = (45, 90, 135)


def _ts() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _extract_code(text: str) -> str:
    m = re.search(r"```(?:python3?|py)?\s*\n(.*?)```", text, re.S | re.I)
    return (m.group(1) if m else text).strip()


def _ask_ollama(base_url: str, prompt: str) -> str:
    payload = {
        "model": MODEL,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are an expert LeetCode Python 3 solver. "
                    "Return ONLY valid Python 3 code inside a single ```python``` block "
                    "matching the exact class and method signature from the starter code."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        "stream": False,
        "keep_alive": -1,
    }
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0",
        },
    )
    with urllib.request.urlopen(req, timeout=300) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return data.get("message", {}).get("content", "")


async def _call_json(session: ClientSession, name: str, args: dict | None = None) -> dict:
    res = await session.call_tool(name, args or {})
    text = "\n".join(c.text for c in res.content if hasattr(c, "text"))
    try:
        return json.loads(text)
    except Exception:
        return {"raw": text}


async def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python kaggle_solver.py https://xxxx.trycloudflare.com")
        sys.exit(1)

    ollama_url = sys.argv[1].rstrip("/")
    params = StdioServerParameters(
        command=sys.executable,
        args=["leetcode_mcp.py"],
        env={**os.environ, "PYTHONUTF8": "1"},
    )

    block_hits = 0

    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            await session.list_tools()

            while True:
                prob = await _call_json(session, "get_next_problem")
                if prob.get("done"):
                    print(f"[{_ts()}] Queue complete.")
                    break

                slug = prob["title_slug"]
                starter = prob.get("python3_starter", "")
                desc = prob.get("description", "")

                prompt = (
                    f"Problem: {prob.get('title')} ({prob.get('difficulty')})\n\n"
                    f"{desc}\n\n"
                    f"Starter code:\n```python\n{starter}\n```"
                )

                accepted = False
                abort_run = False

                for attempt in range(1, MAX_ATTEMPTS + 1):
                    try:
                        reply = await asyncio.to_thread(_ask_ollama, ollama_url, prompt)
                    except urllib.error.HTTPError as e:
                        print(f"[{_ts()}] [OLLAMA HTTP {e.code}] {slug}", flush=True)
                        break
                    except Exception as e:
                        print(f"[{_ts()}] [OLLAMA ERROR] {slug}: {e}", flush=True)
                        break

                    code = _extract_code(reply)
                    verdict = await _call_json(
                        session,
                        "submit_solution",
                        {"title_slug": slug, "lang": "python3", "typed_code": code},
                    )
                    status_msg = verdict.get("status_msg", "")

                    if status_msg == "Accepted":
                        accepted = True
                        block_hits = 0
                        break

                    if status_msg in ("HTTP 403", "HTTP 404", "HTTP 499"):
                        wait = BACKOFF_ON_BLOCK[min(block_hits, len(BACKOFF_ON_BLOCK) - 1)]
                        block_hits += 1
                        print(
                            f"[{_ts()}] [{status_msg}] {slug} — {verdict.get('hint', '')} "
                            f"(backing off {wait}s)",
                            flush=True,
                        )
                        if block_hits > len(BACKOFF_ON_BLOCK):
                            print(
                                f"[{_ts()}] Stopping: repeated {status_msg} errors. "
                                "Refresh .env cookies or verify account email.",
                                flush=True,
                            )
                            abort_run = True
                            break
                        await asyncio.sleep(wait)
                        continue

                    prompt = (
                        f"Your previous Python 3 solution for {slug} failed with: {status_msg}\n"
                        f"Details: {json.dumps(verdict)}\n\n"
                        f"Previous code:\n```python\n{code}\n```\n\n"
                        "Fix the bug and return ONLY the corrected Python 3 code block."
                    )

                if abort_run:
                    break

                if not accepted:
                    await _call_json(
                        session,
                        "mark_problem_status",
                        {"title_slug": slug, "status": "failed"},
                    )

                st = await _call_json(session, "get_queue_status")
                tag = "ACCEPTED" if accepted else "FAILED"
                print(
                    f"[{_ts()}] [{tag}] {slug} | "
                    f"Completed: {st.get('completed', 0)} | "
                    f"Pending: {st.get('pending', 0)} | "
                    f"Failed: {st.get('failed', 0)}",
                    flush=True,
                )

                await asyncio.sleep(DELAY_SECONDS + random.uniform(0, 3))


if __name__ == "__main__":
    asyncio.run(main())
