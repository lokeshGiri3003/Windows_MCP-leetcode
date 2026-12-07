# LeetCode MCP Server & Automated Solver

A local Model Context Protocol (MCP) server for LeetCode paired with an interactive chat client (`mcp_chat.py`) and an automated solver (`kaggle_solver.py`). It connects to `qwen2.5-coder:14b` hosted via Ollama on a Kaggle GPU through a Cloudflare Tunnel.

## Project Structure

```text
MCP_leetcode/
├── leetcode_mcp.py      # FastMCP (v1) server exposing 10 LeetCode tools over stdio
├── mcp_chat.py          # Interactive CLI chat client with JSON tool-call fallback
├── kaggle_solver.py     # Automated queue solver with retries, pacing, and backoff
├── requirements.txt     # Python dependencies (pinned to mcp<2)
├── .env                 # Local LeetCode session cookies (never commit to Git)
└── problem_queue.json   # Local queue of pending, completed, and failed problem slugs
```

## Prerequisites

- **Windows 10/11** with PowerShell and **Python 3.10+** (tested on Python 3.14)
- **LeetCode Account** with a **verified email address** (unverified accounts receive `HTTP 404` when submitting)
- **Kaggle Account** with GPU accelerator enabled (**T4 x2** or **P100**)

---

## Step 1: Set Up the Local Environment (Windows)

Open PowerShell inside your project folder, create a virtual environment, and install the pinned dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

> **Note:** `requirements.txt` pins `mcp<2`. Do **not** upgrade to `mcp` 2.x, as it removes `mcp.server.fastmcp` and causes `MCPError: Connection closed`.

---

## Step 2: Configure `.env` and Verify LeetCode Auth

1. Log in to [leetcode.com](https://leetcode.com) in your browser.
2. Open `https://leetcode.com/profile/account/` and verify your email address if it is not already verified.
3. Open browser DevTools (`F12`) → **Application** → **Cookies** → `https://leetcode.com`.
4. Copy the values of `LEETCODE_SESSION` and `csrftoken` into a `.env` file in the project root (no quotes, no trailing spaces):

```env
LEETCODE_SESSION=your_session_cookie_here
LEETCODE_CSRF_TOKEN=your_csrf_token_here
```

5. Run this check in PowerShell to confirm both authentication and email verification:

```powershell
python -c "import os, httpx; from dotenv import load_dotenv; load_dotenv(override=True); s=os.getenv('LEETCODE_SESSION',''); c=os.getenv('LEETCODE_CSRF_TOKEN',''); r=httpx.post('[https://leetcode.com/graphql](https://leetcode.com/graphql)', json={'query':'{ userStatus { isSignedIn username isVerified } }'}, headers={'Cookie':f'LEETCODE_SESSION={s}; csrftoken={c}','x-csrftoken':c,'Referer':'[https://leetcode.com](https://leetcode.com)'}, timeout=15); print(r.text)"
```

Confirm the output shows both `"isSignedIn":true` and `"isVerified":true` before proceeding.

---

## Step 3: Start Ollama + Cloudflare Tunnel on Kaggle

1. Create a new Kaggle notebook and enable **Internet** + a **GPU** (**T4 x2** or **P100**) in the right-hand settings panel.
2. Run the Kaggle setup cell. It starts Ollama with `OLLAMA_ORIGINS="*"` and launches `cloudflared` with `--http-host-header=localhost:11434` (which prevents `HTTP 403` errors) and prints a public `https://xxxx.trycloudflare.com` URL.
3. Verify the tunnel from Windows PowerShell:

```powershell
curl.exe -s -w "`nHTTP_CODE:%{http_code}`n" [https://YOUR-TUNNEL-URL.trycloudflare.com/api/tags](https://YOUR-TUNNEL-URL.trycloudflare.com/api/tags)
```

Confirm it prints JSON listing `qwen2.5-coder:14b` followed by `HTTP_CODE:200`.

---

## Step 4: Build the Problem Queue

Start the interactive MCP chat client:

```powershell
$env:PYTHONUTF8 = "1"
python .\mcp_chat.py [https://YOUR-TUNNEL-URL.trycloudflare.com](https://YOUR-TUNNEL-URL.trycloudflare.com)
```

At the `You >` prompt, generate `problem_queue.json`:

```text
get me 500 easy problems and run build_problem_queue
```

Interactive commands:
- `/tools` — list all loaded MCP tools
- `/clear` — reset conversation history
- `/exit` — close the chat client

---

## Step 5: Run the Automated Solver

Start `kaggle_solver.py` to solve and submit problems from `problem_queue.json`. The pipeline below forces UTF-8, streams live output, avoids PowerShell's red `NativeCommandError` wrapper on MCP `stderr` logs, and appends everything to `kaggle_solve.log`:

```powershell
$env:PYTHONUTF8 = "1"
python -u .\kaggle_solver.py [https://YOUR-TUNNEL-URL.trycloudflare.com](https://YOUR-TUNNEL-URL.trycloudflare.com) 2>&1 | ForEach-Object { "$_" } | Tee-Object -FilePath kaggle_solve.log -Append
```

---

## Queue Management Commands

**Check current queue counts:**

```powershell
python -c "import json; q=json.load(open('problem_queue.json', encoding='utf-8')); print({k: len(v) for k, v in q.items()})"
```

**Copy `failed` problems into `pending` (keeps `failed` list intact, avoids duplicates):**

```powershell
python -c "import json; p='problem_queue.json'; q=json.load(open(p, encoding='utf-8')); q['pending']=list(dict.fromkeys(q['failed']+q['pending'])); json.dump(q, open(p,'w', encoding='utf-8'), indent=2); print('Pending:', len(q['pending']), '| Failed:', len(q['failed']))"
```

**Move `failed` problems back to `pending` (clears `failed` list):**

```powershell
python -c "import json; p='problem_queue.json'; q=json.load(open(p, encoding='utf-8')); q['pending']=list(dict.fromkeys(q['failed']+q['pending'])); q['failed']=[]; json.dump(q, open(p,'w', encoding='utf-8'), indent=2); print('Pending:', len(q['pending']), '| Failed:', len(q['failed']))"
```

---

## Available MCP Tools

| Tool | Description |
| :--- | :--- |
| `get_daily_problem` | Fetch today's LeetCode Daily Coding Challenge with description and starter code |
| `get_problem` | Fetch a problem by its URL slug (e.g., `two-sum`, `lru-cache`) |
| `search_problems` | Search problems by keyword and difficulty (`EASY`, `MEDIUM`, `HARD`) |
| `get_user_profile` | Fetch solved problem counts and recent accepted submissions for a username |
| `run_test_cases` | Run code against example or custom test cases without submitting |
| `submit_solution` | Submit code, poll for the final verdict, and auto-update `problem_queue.json` if Accepted |
| `build_problem_queue` | Fetch unsolved, free problems and save them to `problem_queue.json` |
| `get_next_problem` | Return the next pending problem from `problem_queue.json` |
| `mark_problem_status` | Mark a queued problem as `completed` or `failed` |
| `get_queue_status` | Return counts of `pending`, `completed`, and `failed` problems |

---

## Troubleshooting

| Symptom | Cause | Fix |
| :--- | :--- | :--- |
| `MCPError: Connection closed` | `mcp` 2.x is installed instead of 1.x | Run `python -m pip install "mcp<2"` inside `.venv` |
| `[HTTP 403]` from tunnel | Ollama rejected the external `Host` header or Cloudflare blocked Python's default UA | Restart `cloudflared` on Kaggle with `--http-host-header=localhost:11434` and `OLLAMA_ORIGINS="*"` |
| `HTTP 404` on `/submit/` | Account email is unverified (`isVerified: false`) or session is signed out | Verify your email at `https://leetcode.com/profile/account/` and refresh `.env` cookies |
| `HTTP 499` on `/submit/` | Expired/rotated `LEETCODE_SESSION` or `csrftoken`, or Cloudflare rejected the request | Refresh both cookies from an active browser session in `.env` |
| Model prints JSON instead of running tool | Qwen emitted tool call as plain text in `content` | Ensure you are using the updated `mcp_chat.py` with `_extract_json_tool_calls` |
| Red `NativeCommandError` in PowerShell | PowerShell treating MCP's `stderr` status logs as errors under `*>&1` | Use `2>&1 \| ForEach-Object { "$_" } \| Tee-Object ...` |
