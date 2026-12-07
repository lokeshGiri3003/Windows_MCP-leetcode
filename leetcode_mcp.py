import asyncio
import json
import os
import re
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

load_dotenv(override=True)

mcp = FastMCP("leetcode")

LEETCODE_GRAPHQL = "https://leetcode.com/graphql"
QUEUE_FILE = Path(__file__).resolve().parent / "problem_queue.json"

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


def _get_auth() -> tuple[str, str]:
    load_dotenv(override=True)
    session = os.getenv("LEETCODE_SESSION", "").strip().strip('"').strip("'")
    csrf = (
        os.getenv("LEETCODE_CSRF_TOKEN")
        or os.getenv("CSRF_TOKEN", "")
    ).strip().strip('"').strip("'")
    return session, csrf


def _headers(referer: str = "https://leetcode.com/") -> dict[str, str]:
    session, csrf = _get_auth()
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/plain, */*",
        "Origin": "https://leetcode.com",
        "Referer": referer,
        "User-Agent": BROWSER_UA,
    }
    if csrf:
        headers["x-csrftoken"] = csrf
    cookies = []
    if session:
        cookies.append(f"LEETCODE_SESSION={session}")
    if csrf:
        cookies.append(f"csrftoken={csrf}")
    if cookies:
        headers["Cookie"] = "; ".join(cookies)
    return headers


def _strip_html(html: str) -> str:
    text = re.sub(r"<[^>]+>", "", html or "")
    for old, new in (
        ("&nbsp;", " "),
        ("&lt;", "<"),
        ("&gt;", ">"),
        ("&amp;", "&"),
        ("&quot;", '"'),
        ("&#39;", "'"),
    ):
        text = text.replace(old, new)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _load_queue() -> dict[str, list[str]]:
    if QUEUE_FILE.exists():
        data = json.loads(QUEUE_FILE.read_text(encoding="utf-8"))
        return {
            "pending": list(data.get("pending", [])),
            "completed": list(data.get("completed", [])),
            "failed": list(data.get("failed", [])),
        }
    return {"pending": [], "completed": [], "failed": []}


def _save_queue(q: dict[str, list[str]]) -> None:
    QUEUE_FILE.write_text(json.dumps(q, indent=2), encoding="utf-8")


async def _graphql(query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post(
            LEETCODE_GRAPHQL,
            json={"query": query, "variables": variables or {}},
            headers=_headers(),
        )
        r.raise_for_status()
        return r.json()


async def _fetch_problem_detail(title_slug: str) -> dict[str, Any]:
    query = """
    query questionData($titleSlug: String!) {
      question(titleSlug: $titleSlug) {
        questionId
        questionFrontendId
        title
        titleSlug
        difficulty
        content
        exampleTestcases
        codeSnippets { lang langSlug code }
      }
    }
    """
    data = await _graphql(query, {"titleSlug": title_slug})
    q = (data.get("data") or {}).get("question")
    if not q:
        raise ValueError(f"Problem not found: {title_slug}")
    snippets = {s["langSlug"]: s["code"] for s in (q.get("codeSnippets") or [])}
    return {
        "question_id": q["questionId"],
        "frontend_id": q["questionFrontendId"],
        "title": q["title"],
        "title_slug": q["titleSlug"],
        "difficulty": q["difficulty"],
        "description": _strip_html(q.get("content", "")),
        "example_testcases": q.get("exampleTestcases", ""),
        "python3_starter": snippets.get("python3", ""),
        "available_langs": list(snippets.keys()),
    }


@mcp.tool()
async def get_daily_problem() -> str:
    """Fetch today's LeetCode Daily Coding Challenge with description and starter code."""
    query = """
    query questionOfToday {
      activeDailyCodingChallengeQuestion {
        date
        question { titleSlug }
      }
    }
    """
    data = await _graphql(query)
    daily = (data.get("data") or {}).get("activeDailyCodingChallengeQuestion")
    if not daily:
        return json.dumps({"error": "Could not fetch daily problem"})
    detail = await _fetch_problem_detail(daily["question"]["titleSlug"])
    detail["date"] = daily["date"]
    return json.dumps(detail, indent=2)


@mcp.tool()
async def get_problem(title_slug: str) -> str:
    """Fetch a LeetCode problem by its URL slug (e.g., 'two-sum', 'lru-cache')."""
    detail = await _fetch_problem_detail(title_slug)
    return json.dumps(detail, indent=2)


@mcp.tool()
async def search_problems(
    query: str = "",
    difficulty: str = "",
    limit: int = 20,
) -> str:
    """Search LeetCode problems. difficulty can be EASY, MEDIUM, or HARD."""
    filters: dict[str, Any] = {}
    if query:
        filters["searchKeywords"] = query
    if difficulty:
        filters["difficulty"] = difficulty.upper()

    gql = """
    query problemsetQuestionList($categorySlug: String, $limit: Int, $skip: Int, $filters: QuestionListFilterInput) {
      problemsetQuestionList: questionList(
        categorySlug: $categorySlug
        limit: $limit
        skip: $skip
        filters: $filters
      ) {
        total: totalNum
        questions: data {
          frontendQuestionId: questionFrontendId
          title
          titleSlug
          difficulty
          paidOnly: isPaidOnly
          status
        }
      }
    }
    """
    data = await _graphql(
        gql,
        {"categorySlug": "", "limit": limit, "skip": 0, "filters": filters},
    )
    items = ((data.get("data") or {}).get("problemsetQuestionList") or {}).get("questions") or []
    return json.dumps(items, indent=2)


@mcp.tool()
async def get_user_profile(username: str) -> str:
    """Fetch a LeetCode user's solved problem counts and recent accepted submissions."""
    gql = """
    query userProfile($username: String!) {
      matchedUser(username: $username) {
        username
        submitStats: submitStatsGlobal {
          acSubmissionNum { difficulty count submissions }
        }
      }
      recentAcSubmissionList(username: $username, limit: 10) {
        title
        titleSlug
        timestamp
        lang
      }
    }
    """
    data = await _graphql(gql, {"username": username})
    return json.dumps(data.get("data") or {}, indent=2)


@mcp.tool()
async def run_test_cases(
    title_slug: str,
    lang: str,
    typed_code: str,
    data_input: str = "",
) -> str:
    """Run code against LeetCode's example (or custom) test cases without submitting."""
    detail = await _fetch_problem_detail(title_slug)
    referer = f"https://leetcode.com/problems/{title_slug}/"
    payload = {
        "lang": lang,
        "question_id": detail["question_id"],
        "typed_code": typed_code,
        "data_input": data_input or detail["example_testcases"],
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post(
            f"https://leetcode.com/problems/{title_slug}/interpret_solution/",
            json=payload,
            headers=_headers(referer),
        )
        if r.status_code != 200:
            return json.dumps({"error": f"HTTP {r.status_code}", "body": r.text[:300]})
        interpret_id = r.json().get("interpret_id")
        for _ in range(20):
            await asyncio.sleep(1.5)
            chk = await client.get(
                f"https://leetcode.com/submissions/detail/{interpret_id}/check/",
                headers=_headers(referer),
            )
            res = chk.json()
            if res.get("state") == "SUCCESS":
                return json.dumps(res, indent=2)
    return json.dumps({"error": "Timed out waiting for test result"})


@mcp.tool()
async def submit_solution(title_slug: str, lang: str, typed_code: str) -> str:
    """Submit a solution to LeetCode, return the final verdict, and auto-update the queue if Accepted."""
    detail = await _fetch_problem_detail(title_slug)
    referer = f"https://leetcode.com/problems/{title_slug}/"
    payload = {
        "lang": lang,
        "question_id": detail["question_id"],
        "typed_code": typed_code,
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post(
            f"https://leetcode.com/problems/{title_slug}/submit/",
            json=payload,
            headers=_headers(referer),
        )
        if r.status_code != 200:
            hint = ""
            if r.status_code == 404:
                hint = "Check that LEETCODE_SESSION is signed in AND email is verified."
            elif r.status_code == 499:
                hint = "Session/CSRF expired or Cloudflare blocked the request; refresh cookies in .env."
            return json.dumps({
                "status_msg": f"HTTP {r.status_code}",
                "hint": hint,
                "body": r.text[:250],
            })

        submission_id = r.json().get("submission_id")
        if not submission_id:
            return json.dumps({"status_msg": "No submission_id returned", "raw": r.json()})

        for _ in range(25):
            await asyncio.sleep(2.0)
            chk = await client.get(
                f"https://leetcode.com/submissions/detail/{submission_id}/check/",
                headers=_headers(referer),
            )
            res = chk.json()
            if res.get("state") == "SUCCESS":
                verdict = {
                    "submission_id": submission_id,
                    "status_msg": res.get("status_msg"),
                    "runtime": res.get("status_runtime"),
                    "memory": res.get("status_memory"),
                    "total_correct": res.get("total_correct"),
                    "total_testcases": res.get("total_testcases"),
                    "compile_error": res.get("full_compile_error") or res.get("compile_error"),
                    "runtime_error": res.get("full_runtime_error") or res.get("runtime_error"),
                    "last_testcase": res.get("last_testcase"),
                    "expected_output": res.get("expected_output"),
                    "code_output": res.get("code_output"),
                }
                if res.get("status_msg") == "Accepted":
                    q = _load_queue()
                    if title_slug in q["pending"]:
                        q["pending"].remove(title_slug)
                    if title_slug in q["failed"]:
                        q["failed"].remove(title_slug)
                    if title_slug not in q["completed"]:
                        q["completed"].append(title_slug)
                    _save_queue(q)
                return json.dumps(verdict, indent=2)

    return json.dumps({"status_msg": "Timeout waiting for submission verdict"})


@mcp.tool()
async def build_problem_queue(count: int = 100, difficulty: str = "EASY") -> str:
    """Fetch up to `count` unsolved, free LeetCode problems and save them to a local queue."""
    gql = """
    query problemsetQuestionList($categorySlug: String, $limit: Int, $skip: Int, $filters: QuestionListFilterInput) {
      problemsetQuestionList: questionList(
        categorySlug: $categorySlug
        limit: $limit
        skip: $skip
        filters: $filters
      ) {
        total: totalNum
        questions: data {
          titleSlug
          paidOnly: isPaidOnly
          status
        }
      }
    }
    """
    filters: dict[str, Any] = {}
    if difficulty:
        filters["difficulty"] = difficulty.upper()

    pending: list[str] = []
    skip = 0
    page_size = 100

    while len(pending) < count:
        data = await _graphql(
            gql,
            {"categorySlug": "", "limit": page_size, "skip": skip, "filters": filters},
        )
        qs = ((data.get("data") or {}).get("problemsetQuestionList") or {}).get("questions") or []
        if not qs:
            break
        for q in qs:
            if not q.get("paidOnly") and q.get("status") != "ac":
                pending.append(q["titleSlug"])
                if len(pending) >= count:
                    break
        skip += page_size

    queue = {"pending": pending, "completed": [], "failed": []}
    _save_queue(queue)
    return json.dumps(
        {"saved": str(QUEUE_FILE), "pending": len(pending), "difficulty": difficulty.upper()},
        indent=2,
    )


@mcp.tool()
async def get_next_problem() -> str:
    """Return the next pending problem from the queue with full description and starter code."""
    q = _load_queue()
    if not q["pending"]:
        return json.dumps({"done": True, "message": "No pending problems in queue."})
    slug = q["pending"][0]
    detail = await _fetch_problem_detail(slug)
    return json.dumps(detail, indent=2)


@mcp.tool()
async def mark_problem_status(title_slug: str, status: str) -> str:
    """Mark a queued problem as 'completed' or 'failed' so it is not repeated."""
    if status not in ("completed", "failed"):
        return json.dumps({"error": "status must be 'completed' or 'failed'"})
    q = _load_queue()
    if title_slug in q["pending"]:
        q["pending"].remove(title_slug)
    other = "failed" if status == "completed" else "completed"
    if title_slug in q[other]:
        q[other].remove(title_slug)
    if title_slug not in q[status]:
        q[status].append(title_slug)
    _save_queue(q)
    return json.dumps({
        "title_slug": title_slug,
        "status": status,
        "pending": len(q["pending"]),
        "completed": len(q["completed"]),
        "failed": len(q["failed"]),
    })


@mcp.tool()
async def get_queue_status() -> str:
    """Check how many problems are pending, completed, and failed in the local queue."""
    q = _load_queue()
    return json.dumps({
        "pending": len(q["pending"]),
        "completed": len(q["completed"]),
        "failed": len(q["failed"]),
    })


if __name__ == "__main__":
    mcp.run()
