#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["httpx", "python-dotenv", "firecrawl", "context.dev"]
# ///
"""Multi-provider web access: search and read pages through several APIs.

Providers: keenable, you, linkup, parallel, exa, tavily, jina, firecrawl,
context, zenrows, crawl4ai, scrapfly.
The agent chooses the providers with --providers (ordered list).
Mode "fallback" (default) stops at the first provider that succeeds.
Mode "all" runs every chosen provider and shows each result.
Every call is logged to logs/usage.jsonl (no keys, no headers).
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
LOG = HERE / "logs" / "usage.jsonl"
TIMEOUT = 90.0

KEYS = {
    "exa": "EXA_API_KEY",
    "tavily": "TAVILY_API_KEY",
    "jina": "JINA_API_KEY",
    "parallel": "PARALLEL_API_KEY",
    "firecrawl": "FIRECRAWL_API_KEY",
    "context": "CONTEXT_DEV_API_KEY",
    "scrapfly": "SCRAPFLY_API_KEY",
    "linkup": "LINKUP_API_KEY",
    "keenable": "KEENABLE_API_KEY",
    "you": "YOU_API_KEY",
    "zenrows": "ZENROWS_API_KEY",
    "crawl4ai": None,  # local open-source library, no key
}

# Default order: cheapest and most reliable first. Change it here.
DEFAULT_ORDER = {
    "search": ["keenable", "parallel", "exa", "you", "linkup", "tavily", "jina", "context", "firecrawl"],
    "read": ["keenable", "jina", "you", "tavily", "linkup", "context", "exa", "parallel",
             "zenrows", "crawl4ai", "firecrawl", "scrapfly"],
}

COST_NOTE = {
    "exa": "search ~$0.007, contents ~$0.001/page",
    "tavily": "1 credit/search, 1 credit per 5 extracted pages (1,000 free/month)",
    "jina": "billed by output tokens (10M free tokens on a new key, non-commercial)",
    "parallel": "~$0.001-0.005 per search or extract",
    "firecrawl": "1 credit/page, 2 credits/search (1,000 free credits each month)",
    "context": "1 credit/search, page or PDF",
    "scrapfly": "1 credit/page, +5 with --render, much more with --unblock",
    "linkup": "~$0.005/search, fetch per page ($20 free each month with a work email)",
    "keenable": "~$0.004 per search or fetch (100k free requests each month)",
    "you": "~$0.005/search, ~$0.001/page ($100 free credit for new accounts)",
    "zenrows": "~$0.001/page, more with --render or --unblock (5,000 free/month)",
    "crawl4ai": "free, runs a local browser (slow on first run)",
}

BLOCK_MARKERS = re.compile(
    r"just a moment\.\.\.|attention required|verify you are human|access denied|"
    r"enable javascript and cookies|captcha|are you a robot|request blocked",
    re.I,
)


# ---------- helpers ----------

def key(p: str) -> str:
    if KEYS[p] is None:
        return "local"
    return os.environ.get(KEYS[p], "").strip()


def secrets() -> list[str]:
    return [v for v in (key(p) for p in KEYS if KEYS[p]) if len(v) >= 8]


def redact(s: str) -> str:
    for v in secrets():
        s = s.replace(v, "***")
    return s


def log(rec: dict) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    rec = {"ts": dt.datetime.now().astimezone().isoformat(timespec="seconds"), **rec}
    with LOG.open("a") as f:
        f.write(redact(json.dumps(rec, ensure_ascii=False)) + "\n")


def http(method: str, url: str, **kw) -> httpx.Response:
    with httpx.Client(timeout=TIMEOUT, follow_redirects=True) as c:
        return c.request(method, url, **kw)


def check(r: httpx.Response) -> dict:
    try:
        j = r.json()
    except ValueError:
        j = {"_text": r.text[:500]}
    if r.status_code >= 400:
        msg = j.get("error") or j.get("message") or j.get("detail") or j.get("_text") or ""
        raise RuntimeError(f"HTTP {r.status_code}: {str(msg)[:300]}")
    return j


# ---------- search adapters: return list of {title, url, snippet}, cost ----------

def s_exa(q, n):
    j = check(http("POST", "https://api.exa.ai/search", headers={"x-api-key": key("exa")},
                   json={"query": q, "numResults": n, "contents": {"highlights": True}}))
    res = [{"title": r.get("title"), "url": r.get("url"),
            "snippet": " … ".join(r.get("highlights") or []) or (r.get("text") or "")[:400]}
           for r in j.get("results", [])]
    return res, f"${(j.get('costDollars') or {}).get('total')}"


def s_tavily(q, n):
    j = check(http("POST", "https://api.tavily.com/search",
                   headers={"Authorization": f"Bearer {key('tavily')}"},
                   json={"query": q, "max_results": n}))
    return [{"title": r.get("title"), "url": r.get("url"), "snippet": r.get("content")}
            for r in j.get("results", [])], "1 credit"


def s_jina(q, n):
    j = check(http("GET", "https://s.jina.ai/", params={"q": q, "num": n},
                   headers={"Authorization": f"Bearer {key('jina')}", "Accept": "application/json",
                            "X-Respond-With": "no-content"}))
    data = j.get("data") or []
    tok = ((j.get("meta") or {}).get("usage") or {}).get("tokens")
    return [{"title": r.get("title"), "url": r.get("url"), "snippet": r.get("description")}
            for r in data[:n]], f"{tok} tokens"


def s_parallel(q, n):
    j = check(http("POST", "https://api.parallel.ai/v1/search", headers={"x-api-key": key("parallel")},
                   json={"objective": q, "search_queries": [q], "advanced_settings": {"max_results": n}}))
    return [{"title": r.get("title"), "url": r.get("url"),
             "snippet": "\n".join(r.get("excerpts") or [])[:600]}
            for r in j.get("results", [])], _parallel_usage(j)


def s_firecrawl(q, n):
    j = check(http("POST", "https://api.firecrawl.dev/v2/search",
                   headers={"Authorization": f"Bearer {key('firecrawl')}"}, json={"query": q, "limit": n}))
    web = (j.get("data") or {}).get("web") or []
    return [{"title": r.get("title"), "url": r.get("url"), "snippet": r.get("description")}
            for r in web], f"{j.get('creditsUsed')} credits"


def s_context(q, n):
    j = check(http("POST", "https://api.context.dev/v1/web/search",
                   headers={"Authorization": f"Bearer {key('context')}"},
                   json={"query": q, "numResults": max(10, min(n, 100))}))
    km = j.get("key_metadata") or {}
    items = [{"title": r.get("title"), "url": r.get("url"), "snippet": r.get("description")}
             for r in (j.get("results") or [])[:n]]
    return items, f"{km.get('credits_consumed')} credit(s), {km.get('credits_remaining')} left"


def s_linkup(q, n):
    j = check(http("POST", "https://api.linkup.so/v1/search",
                   headers={"Authorization": f"Bearer {key('linkup')}"},
                   json={"q": q, "depth": "standard", "outputType": "searchResults", "maxResults": n}))
    return [{"title": r.get("name"), "url": r.get("url"), "snippet": (r.get("content") or "")[:600]}
            for r in (j.get("results") or [])[:n]], "standard search"


def s_keenable(q, n):
    j = check(http("POST", "https://api.keenable.ai/v1/search", headers={"X-API-Key": key("keenable")},
                   json={"query": q}))
    return [{"title": r.get("title"), "url": r.get("url"),
             "snippet": r.get("snippet") or r.get("description")}
            for r in (j.get("results") or [])[:n]], _keenable_usage(j)


def s_you(q, n):
    r = http("POST", "https://ydc-index.io/v1/search", headers={"X-API-Key": key("you")},
             json={"query": q, "count": n})
    j = check(r)
    web = (j.get("results") or {}).get("web") or []
    return [{"title": x.get("title"), "url": x.get("url"),
             "snippet": " … ".join(x.get("snippets") or []) or x.get("description")}
            for x in web[:n]], _you_usage(r)


def _keenable_usage(j):
    u = j.get("usage") or {}
    return f"${(u.get('cost') or {}).get('amount')}, {u.get('credits_remaining')} free left" if u else None


def _you_usage(r):
    try:
        return f"${json.loads(r.headers.get('x-ydc-usage', '{}')).get('estimated_cost_usd')}"
    except ValueError:
        return None


def _parallel_usage(j):
    return ", ".join(f"{u.get('name')} x{u.get('count')}" for u in (j.get("usage") or [])) or None


SEARCH = {"exa": s_exa, "tavily": s_tavily, "jina": s_jina, "parallel": s_parallel,
          "firecrawl": s_firecrawl, "linkup": s_linkup, "keenable": s_keenable, "you": s_you,
          "context": s_context}


# ---------- read adapters: return (title, markdown), cost ----------

def r_jina(u, o):
    h = {"Authorization": f"Bearer {key('jina')}", "Accept": "application/json"}
    if o.main_only:
        h["X-Retain-Images"] = "none"
    j = check(http("GET", "https://r.jina.ai/" + u, headers=h))
    d = j.get("data") or {}
    tok = (d.get("usage") or {}).get("tokens")
    return d.get("title"), d.get("content") or "", f"{tok} tokens"


def r_tavily(u, o):
    j = check(http("POST", "https://api.tavily.com/extract",
                   headers={"Authorization": f"Bearer {key('tavily')}"},
                   json={"urls": [u], "format": "markdown",
                         "extract_depth": "advanced" if o.render else "basic"}))
    res = j.get("results") or []
    if not res:
        fail = (j.get("failed_results") or [{}])[0]
        raise RuntimeError(f"failed: {fail.get('error') or 'no result'}")
    return res[0].get("title"), res[0].get("raw_content") or "", "extract"


def r_context(u, o):
    body = {"url": u, "formats": {"markdown": True}}
    if o.main_only:
        body["sharedParams"] = {"mainContentOnly": True}
    j = check(http("POST", "https://api.context.dev/v1/web/scrape",
                   headers={"Authorization": f"Bearer {key('context')}"}, json=body))
    md = j.get("markdown") or {}
    if isinstance(md, dict) and md.get("success") is False:
        raise RuntimeError(f"{md.get('error_code')}: {md.get('message')}")
    km = j.get("key_metadata") or {}
    return ((j.get("metadata") or {}).get("title"), md.get("data") or "",
            f"{km.get('credits_consumed')} credit(s), {km.get('credits_remaining')} left")


def r_exa(u, o):
    j = check(http("POST", "https://api.exa.ai/contents", headers={"x-api-key": key("exa")},
                   json={"urls": [u], "text": True}))
    st = (j.get("statuses") or [{}])[0]
    if st.get("status") not in (None, "success"):
        raise RuntimeError(f"status {st.get('status')}: {st.get('error')}")
    res = (j.get("results") or [{}])[0]
    return res.get("title"), res.get("text") or "", f"${(j.get('costDollars') or {}).get('total')}"


def r_parallel(u, o):
    j = check(http("POST", "https://api.parallel.ai/v1/extract", headers={"x-api-key": key("parallel")},
                   json={"urls": [u], "advanced_settings": {"full_content": True}}))
    res = j.get("results") or []
    if not res:
        err = (j.get("errors") or [{}])[0]
        raise RuntimeError(f"{err.get('error_type')}: {err.get('content')}")
    r = res[0]
    return r.get("title"), r.get("full_content") or "\n\n".join(r.get("excerpts") or []), _parallel_usage(j)


def r_firecrawl(u, o):
    j = check(http("POST", "https://api.firecrawl.dev/v2/scrape",
                   headers={"Authorization": f"Bearer {key('firecrawl')}"},
                   json={"url": u, "formats": ["markdown"], "onlyMainContent": bool(o.main_only)}))
    d = j.get("data") or {}
    m = d.get("metadata") or {}
    if (m.get("statusCode") or 200) >= 400:
        raise RuntimeError(f"target HTTP {m.get('statusCode')}")
    return m.get("title"), d.get("markdown") or "", f"{m.get('creditsUsed')} credit(s)"


def r_scrapfly(u, o):
    fmt = "markdown:only_content" if o.main_only else "markdown"
    p = {"key": key("scrapfly"), "url": u, "format": fmt}
    if o.render:
        p["render_js"] = "true"
    if o.unblock:
        p["asp"] = "true"
        p["cost_budget"] = str(o.scrapfly_budget)
    j = check(http("GET", "https://api.scrapfly.io/scrape", params=p))
    res = j.get("result") or {}
    sc = res.get("status_code") or 200
    if sc >= 400 or res.get("success") is False:
        raise RuntimeError(f"target HTTP {sc}: {res.get('reason') or ''}")
    cost = ((j.get("context") or {}).get("cost") or {}).get("total")
    return None, res.get("content") or "", f"{cost} credit(s)"


def r_linkup(u, o):
    j = check(http("POST", "https://api.linkup.so/v1/fetch",
                   headers={"Authorization": f"Bearer {key('linkup')}"},
                   json={"url": u, "renderJs": bool(o.render)}))
    return None, j.get("markdown") or "", "fetch"


def r_keenable(u, o):
    j = check(http("POST", "https://api.keenable.ai/v1/fetch", headers={"X-API-Key": key("keenable")},
                   json={"urls": [u], "content": {"max_chars": 2_000_000}}))
    res = (j.get("results") or [{}])[0]
    if res.get("error"):
        e = res["error"]
        raise RuntimeError(e.get("code") or e.get("message") if isinstance(e, dict) else str(e))
    return res.get("title"), res.get("content") or "", _keenable_usage(res)


def r_you(u, o):
    r = http("POST", "https://ydc-index.io/v1/contents", headers={"X-API-Key": key("you")},
             json={"urls": [u], "formats": ["markdown"], "crawl_timeout": 30})
    j = check(r)
    res = (j if isinstance(j, list) else [{}])[0] if j else {}
    return res.get("title"), res.get("markdown") or "", _you_usage(r)


def r_zenrows(u, o):
    p = {"apikey": key("zenrows"), "url": u, "response_type": "markdown"}
    if o.render or o.unblock:
        p["js_render"] = "true"
    if o.unblock:
        p["premium_proxy"] = "true"
    r = http("GET", "https://api.zenrows.com/v1/", params=p)
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
    return None, r.text, f"${r.headers.get('X-Request-Cost')}"


CRAWL4AI_SCRIPT = r"""
import asyncio, json, sys
from crawl4ai import AsyncWebCrawler
async def main():
    async with AsyncWebCrawler() as c:
        r = await c.arun(url=sys.argv[1])
        md = r.markdown
        text = getattr(md, "raw_markdown", None) or str(md or "")
        print(json.dumps({"ok": bool(r.success), "error": r.error_message, "text": text,
                          "title": (r.metadata or {}).get("title")}))
asyncio.run(main())
"""


def r_crawl4ai(u, o):
    import subprocess
    p = subprocess.run(["uv", "run", "--quiet", "--python", "3.12", "--with", "crawl4ai", "python", "-c", CRAWL4AI_SCRIPT, u],
                       capture_output=True, text=True, timeout=300)
    line = (p.stdout.strip().splitlines() or [""])[-1]
    try:
        j = json.loads(line)
    except ValueError:
        raise RuntimeError(f"crawl4ai failed: {(p.stderr or p.stdout)[-300:]}") from None
    if not j.get("ok"):
        raise RuntimeError(f"crawl4ai: {j.get('error')}")
    return j.get("title"), j.get("text") or "", "free (local)"


READ = {"linkup": r_linkup, "keenable": r_keenable, "you": r_you, "zenrows": r_zenrows,
        "crawl4ai": r_crawl4ai, "jina": r_jina, "tavily": r_tavily, "context": r_context, "exa": r_exa,
        "parallel": r_parallel, "firecrawl": r_firecrawl, "scrapfly": r_scrapfly}


# ---------- runner ----------

def judge_read(text: str, min_words: int) -> str | None:
    words = len(text.split())
    if words < min_words:
        return f"too short ({words} words)"
    if words < 400 and BLOCK_MARKERS.search(text[:3000]):
        return "looks like a block or captcha page"
    return None


def run_one(cmd: str, p: str, target: str, o) -> dict:
    t0 = time.perf_counter()
    rec = {"command": cmd, "provider": p, "target": target, "ok": False}
    try:
        if not key(p):
            raise RuntimeError(f"{KEYS[p]} is not set in ~/.env")
        if cmd == "search":
            items, cost = SEARCH[p](target, o.limit)
            rec.update(items=items, cost=cost)
            rec["error"] = None if items else "no results"
        else:
            title, text, cost = READ[p](target, o)
            rec.update(title=title, text=text, cost=cost, words=len(text.split()))
            rec["error"] = judge_read(text, o.min_words)
        rec["ok"] = rec["error"] is None
    except Exception as e:  # noqa: BLE001 - every provider error becomes a fallback step
        rec["error"] = redact(f"{type(e).__name__}: {e}")[:400]
    rec["latency_s"] = round(time.perf_counter() - t0, 2)
    log({k: rec.get(k) for k in ("command", "provider", "target", "ok", "error", "cost",
                                  "latency_s", "words")}
        | ({"results": len(rec.get("items") or [])} if cmd == "search" else {}))
    return rec


def run(cmd: str, target: str, o) -> list[dict]:
    order = parse_providers(o.providers, cmd)
    if o.mode == "all":
        with ThreadPoolExecutor(max_workers=len(order)) as ex:
            return list(ex.map(lambda p: run_one(cmd, p, target, o), order))
    out = []
    for p in order:
        rec = run_one(cmd, p, target, o)
        out.append(rec)
        if rec["ok"]:
            break
        print(f"[{p} failed: {rec['error']} -> next provider]", file=sys.stderr)
    return out


def parse_providers(arg: str | None, cmd: str) -> list[str]:
    valid = SEARCH if cmd == "search" else READ
    if not arg:
        return [p for p in DEFAULT_ORDER[cmd] if key(p)] or DEFAULT_ORDER[cmd]
    names = [x.strip().lower() for x in arg.split(",") if x.strip()]
    bad = [n for n in names if n not in valid]
    if bad:
        raise SystemExit(f"Unknown provider for {cmd}: {', '.join(bad)}. "
                         f"Valid: {', '.join(valid)}")
    return names


def print_results(cmd: str, recs: list[dict], o) -> int:
    if o.json:
        print(json.dumps(recs, ensure_ascii=False, indent=1))
        return 0 if any(r["ok"] for r in recs) else 1
    shown = recs if o.mode == "all" else [r for r in recs if r["ok"]][:1]
    for r in shown:
        head = f"# [{r['provider']}] ok={r['ok']} cost={r.get('cost')} {r['latency_s']}s"
        if r.get("error"):
            head += f" error={r['error']}"
        print(head)
        if cmd == "search":
            for it in r.get("items") or []:
                print(f"\n## {it.get('title')}\n{it.get('url')}\n{(it.get('snippet') or '').strip()[:600]}")
        else:
            text = r.get("text") or ""
            if o.max_chars and len(text) > o.max_chars:
                text = text[: o.max_chars] + f"\n\n[… cut at {o.max_chars} chars]"
            if r.get("title"):
                print(f"Title: {r['title']}")
            if o.output and r["ok"]:
                path = Path(o.output)
                if o.mode == "all":
                    path = path.with_name(f"{path.stem}.{r['provider']}{path.suffix or '.md'}")
                path.write_text(r.get("text") or "")
                print(f"Saved {r.get('words')} words to {path}")
            else:
                print(text)
        print("\n---\n")
    if not any(r["ok"] for r in recs):
        print("All providers failed:", file=sys.stderr)
        for r in recs:
            print(f"  {r['provider']}: {r['error']}", file=sys.stderr)
        return 1
    return 0


# ---------- single-provider commands (Firecrawl and Context.dev) ----------

def cmd_screenshot(url, output):
    from firecrawl import Firecrawl
    data = Firecrawl().scrape(url, formats=["screenshot"]).screenshot
    log({"command": "screenshot", "provider": "firecrawl", "target": url, "ok": bool(data)})
    if data.startswith("http"):
        if output:
            urllib.request.urlretrieve(data, output)
            return f"Screenshot saved to {output}"
        return f"[Screenshot URL: {data}]"
    if data.startswith("data:image"):
        data = data.split(",", 1)[1]
    if output:
        Path(output).write_bytes(base64.b64decode(data))
        return f"Screenshot saved to {output}"
    return f"[Screenshot: {len(data)} bytes base64]"


def cmd_extract(url, schema, prompt):
    from firecrawl import Firecrawl
    spec = {"type": "json", "schema": schema}
    if prompt:
        spec["prompt"] = prompt
    res = Firecrawl().scrape(url, formats=[spec]).json
    log({"command": "extract", "provider": "firecrawl", "target": url, "ok": res is not None,
         "cost": "~5 credits"})
    return res


def cmd_crawl(url, limit, output):
    from firecrawl import Firecrawl
    pages = Firecrawl().crawl(url, limit=limit,
                              scrape_options={"formats": ["markdown"], "onlyMainContent": True}).data
    log({"command": "crawl", "provider": "firecrawl", "target": url, "ok": bool(pages),
         "cost": f"{len(pages)} credits"})
    if output:
        Path(output).mkdir(parents=True, exist_ok=True)
        for i, pg in enumerate(pages):
            Path(f"{output}/page_{i:03d}.md").write_text(pg.markdown or "")
        print(f"Saved {len(pages)} pages to {output}/")
        return
    for pg in pages:
        print(f"## {pg.metadata.title if pg.metadata else 'Untitled'}\n{(pg.markdown or '')[:1000]}\n\n---\n")


def cmd_pdf(url, start, end, ocr, tables):
    if tables or not key("context"):
        if not tables:
            print("[CONTEXT_DEV_API_KEY not set: using Firecrawl, ~1 credit per page]", file=sys.stderr)
        from firecrawl import Firecrawl
        md = Firecrawl().scrape(url, formats=["markdown"]).markdown
        log({"command": "pdf", "provider": "firecrawl", "target": url, "ok": bool(md)})
        return md
    from context.dev import ContextDev
    opts = {"ocr": "auto" if ocr else "off"}
    if start:
        opts["start_page"] = start
    if end:
        opts["end_page"] = end
    page = ContextDev().web.scrape(url=url, formats={"markdown": True},
                                   shared_params={"parsers": {"pdf": opts}})
    md = page.markdown
    meta = page.key_metadata
    log({"command": "pdf", "provider": "context", "target": url, "ok": bool(md.success),
         "cost": f"{meta.credits_consumed} credit(s)"})
    if not md.success:
        raise SystemExit(f"Context.dev failed: {md.error_code}: {md.message}")
    print(f"[Context.dev: {meta.credits_consumed} credit(s), {meta.credits_remaining} left]",
          file=sys.stderr)
    return md.data


def cmd_providers():
    print(f"{'provider':<10} {'key':<4} {'search':<7} {'read':<5} cost")
    for p in KEYS:
        print(f"{p:<10} {('yes' if key(p) else 'NO') if KEYS[p] else 'none':<4} {'yes' if p in SEARCH else '-':<7} "
              f"{'yes' if p in READ else '-':<5} {COST_NOTE[p]}")
    print(f"\nDefault order: search = {','.join(DEFAULT_ORDER['search'])}")
    print(f"               read   = {','.join(DEFAULT_ORDER['read'])}")


def cmd_usage(days):
    if not LOG.exists():
        print("No calls logged yet.")
        return
    since = dt.datetime.now().astimezone() - dt.timedelta(days=days)
    agg: dict = {}
    for line in LOG.read_text().splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if dt.datetime.fromisoformat(r["ts"]) < since:
            continue
        a = agg.setdefault((r.get("provider"), r.get("command")), [0, 0])
        a[0] += 1
        a[1] += 1 if r.get("ok") else 0
    print(f"Calls in the last {days} day(s):")
    print(f"{'provider':<10} {'command':<11} {'calls':>5} {'ok':>5}")
    for (p, c), (n, ok) in sorted(agg.items(), key=lambda x: -x[1][0]):
        print(f"{p:<10} {c:<11} {n:>5} {ok:>5}")


# ---------- CLI ----------

def main():
    load_dotenv()
    load_dotenv(Path.home() / ".env")

    ap = argparse.ArgumentParser(description="Multi-provider web tools")
    sub = ap.add_subparsers(dest="command", required=True)

    def common(sp):
        sp.add_argument("--providers", "-p",
                        help="Ordered, comma-separated list, e.g. exa,tavily. Default: see `providers`.")
        sp.add_argument("--mode", choices=["fallback", "all"], default="fallback",
                        help="fallback: stop at first success (default). all: run every provider.")
        sp.add_argument("--json", action="store_true", help="Print raw normalized JSON")

    s = sub.add_parser("search", help="Search the web")
    s.add_argument("query")
    s.add_argument("--limit", "-n", type=int, default=5)
    common(s)

    for name in ("read", "markdown"):
        r = sub.add_parser(name, help="Read a page as markdown" + (" (alias of read)" if name == "markdown" else ""))
        r.add_argument("url")
        r.add_argument("--main-only", action="store_true", help="Drop nav and footer when supported")
        r.add_argument("--render", action="store_true", help="Render JavaScript (scrapfly, zenrows, linkup, tavily advanced)")
        r.add_argument("--unblock", action="store_true", help="Anti-bot bypass for scrapfly and zenrows (costs more)")
        r.add_argument("--scrapfly-budget", type=int, default=30, help="Max Scrapfly credits with --unblock")
        r.add_argument("--min-words", type=int, default=30, help="Fewer words counts as a failure")
        r.add_argument("--max-chars", type=int, default=0, help="Cut printed text (0 = no limit)")
        r.add_argument("--output", "-o", help="Save markdown to this file")
        common(r)

    ss = sub.add_parser("screenshot", help="Screenshot a page (Firecrawl)")
    ss.add_argument("url")
    ss.add_argument("--output", "-o")

    ex = sub.add_parser("extract", help="Extract structured data with a JSON schema (Firecrawl)")
    ex.add_argument("url")
    ex.add_argument("--schema", required=True)
    ex.add_argument("--prompt")

    cr = sub.add_parser("crawl", help="Crawl a docs site (Firecrawl, 1 credit per page)")
    cr.add_argument("url")
    cr.add_argument("--limit", type=int, default=20)
    cr.add_argument("--output", "-o")

    pdf = sub.add_parser("pdf", help="Read a PDF URL (Context.dev, 1 credit per PDF)")
    pdf.add_argument("url")
    pdf.add_argument("--start", type=int)
    pdf.add_argument("--end", type=int)
    pdf.add_argument("--ocr", action="store_true")
    pdf.add_argument("--tables", action="store_true", help="Use Firecrawl to keep tables (~1 credit/page)")
    pdf.add_argument("--output", "-o")

    sub.add_parser("providers", help="List providers, keys and default order")
    us = sub.add_parser("usage", help="Count logged calls per provider")
    us.add_argument("--days", type=int, default=30)

    o = ap.parse_args()
    c = o.command
    if c == "search":
        sys.exit(print_results("search", run("search", o.query, o), o))
    if c in ("read", "markdown"):
        sys.exit(print_results("read", run("read", o.url, o), o))
    if c == "screenshot":
        print(cmd_screenshot(o.url, o.output))
    elif c == "extract":
        print(json.dumps(cmd_extract(o.url, json.loads(Path(o.schema).read_text()), o.prompt), indent=2))
    elif c == "crawl":
        cmd_crawl(o.url, o.limit, o.output)
    elif c == "pdf":
        text = cmd_pdf(o.url, o.start, o.end, o.ocr, o.tables)
        if o.output:
            Path(o.output).write_text(text)
            print(f"Saved {len(text)} chars to {o.output}")
        else:
            print(text)
    elif c == "providers":
        cmd_providers()
    elif c == "usage":
        cmd_usage(o.days)


if __name__ == "__main__":
    main()
