import asyncio
import json
import os
import sys
import urllib.error
import urllib.request

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

os.environ.setdefault("PYTHONUTF8", "1")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

MODEL = "qwen2.5-coder:14b"


def _extract_json_tool_calls(text: str) -> list[dict]:
    """Fallback parser when Qwen emits tool JSON in content instead of tool_calls."""
    if not text:
        return []
    dec = json.JSONDecoder()
    calls = []
    idx = 0
    while idx < len(text):
        pos = text.find("{", idx)
        if pos == -1:
            break
        try:
            obj, end = dec.raw_decode(text, pos)
            idx = end
            if isinstance(obj, dict) and isinstance(obj.get("name"), str) and "arguments" in obj:
                calls.append({"function": {"name": obj["name"], "arguments": obj["arguments"]}})
        except Exception:
            idx = pos + 1
    return calls


def _ollama_chat(base_url: str, messages: list[dict], tools: list[dict]) -> dict:
    payload = {
        "model": MODEL,
        "messages": messages,
        "tools": tools,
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
        return json.loads(resp.read().decode("utf-8"))


async def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python mcp_chat.py https://xxxx.trycloudflare.com")
        sys.exit(1)

    ollama_url = sys.argv[1].rstrip("/")
    params = StdioServerParameters(
        command=sys.executable,
        args=["leetcode_mcp.py"],
        env={**os.environ, "PYTHONUTF8": "1"},
    )

    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools_resp = await session.list_tools()

            ollama_tools = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description or "",
                        "parameters": t.inputSchema or {"type": "object", "properties": {}},
                    },
                }
                for t in tools_resp.tools
            ]

            print(f"Connected to leetcode_mcp.py ({len(ollama_tools)} tools) + {MODEL}")
            print("Commands: /tools | /clear | /exit\n")

            messages: list[dict] = [
                {
                    "role": "system",
                    "content": (
                        "You are a LeetCode assistant with MCP tools. "
                        "Use the provided tools directly whenever the user asks to fetch, "
                        "queue, test, or submit LeetCode problems."
                    ),
                }
            ]

            while True:
                try:
                    user_input = input("You > ").strip()
                except (EOFError, KeyboardInterrupt):
                    break

                if not user_input:
                    continue
                if user_input == "/exit":
                    break
                if user_input == "/clear":
                    messages = messages[:1]
                    print("Conversation cleared.\n")
                    continue
                if user_input == "/tools":
                    for t in tools_resp.tools:
                        print(f"- {t.name}: {t.description}")
                    print()
                    continue

                messages.append({"role": "user", "content": user_input})

                while True:
                    try:
                        data = await asyncio.to_thread(_ollama_chat, ollama_url, messages, ollama_tools)
                    except urllib.error.HTTPError as e:
                        print(f"[HTTP {e.code}]\n")
                        break
                    except Exception as e:
                        print(f"[ERROR] {e}\n")
                        break

                    msg = data.get("message", {})
                    messages.append(msg)

                    tool_calls = msg.get("tool_calls") or _extract_json_tool_calls(msg.get("content", ""))
                    if not tool_calls:
                        print(f"\nAI > {msg.get('content', '').strip()}\n")
                        break

                    for tc in tool_calls:
                        fn = tc.get("function", {})
                        name = fn.get("name", "")
                        args = fn.get("arguments", {})
                        if isinstance(args, str):
                            args = json.loads(args) if args.strip() else {}
                        print(f"  [TOOL] {name}({json.dumps(args)})")
                        try:
                            res = await session.call_tool(name, args)
                            out = "\n".join(c.text for c in res.content if hasattr(c, "text"))
                        except Exception as e:
                            out = json.dumps({"error": str(e)})
                        print(f"  [RESULT] {out[:300]}{'...' if len(out) > 300 else ''}")
                        messages.append({"role": "tool", "name": name, "content": out})


if __name__ == "__main__":
    asyncio.run(main())
