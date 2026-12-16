---
name: web
description: "Search the web and read web pages through twelve providers (Keenable, You.com, Linkup, Exa, Tavily, Jina, Parallel, Firecrawl, Context.dev, ZenRows, Crawl4AI, Scrapfly), with automatic fallback when one fails. Also takes screenshots, extracts structured data, crawls docs sites and reads PDFs. Use when the built-in WebFetch cannot open a page (error, block, captcha, empty or cut content) or does not return the needed information, when the built-in WebSearch gives no useful result, or when the user asks for this skill, a specific provider, a provider comparison, a screenshot, structured extraction, a crawl or a PDF."
allowed-tools: ["Bash", "Read", "Write"]
---

# Web skill (multi-provider)

One script gives access to twelve web providers. You choose which providers to use for each call.

Script: `~/.claude/skills/web/web.py`. Run it with `uv run`.

The API keys are in `~/.env`. Do not print them.

## Choose the providers

- No `--providers`: the script uses the default order and stops at the first success.
- `--providers exa`: use only Exa.
- `--providers exa,jina`: try Exa first. If Exa fails, try Jina.
- `--mode all`: run every provider in the list and show each result. Use it to compare providers or to get more coverage. It costs one call for each provider.

To see the providers, the keys that are set, the costs and the default order:

```bash
uv run ~/.claude/skills/web/web.py providers
```

| Provider | search | read | Strong point |
|---|---|---|---|
| keenable | yes | yes | 100,000 free requests each month, fast |
| you | yes | yes | fast, cheap page contents |
| linkup | yes | yes | search and fetch, `--render` for JavaScript pages |
| zenrows | - | yes | cheap reader, `--render` and `--unblock` for hard sites |
| crawl4ai | - | yes | free, local browser, no key (about 7 s per page) |
| parallel | yes | yes | cheap, good search excerpts |
| exa | yes | yes | finds official sources, cheap page contents |
| tavily | yes | yes | 1,000 free credits each month |
| jina | yes | yes | fast page reader, free tokens |
| firecrawl | yes | yes | reliable reader, but the most expensive |
| context | yes | yes | 1 credit per search, page or PDF |
| scrapfly | - | yes | blocked sites (`--unblock`), JavaScript pages (`--render`) |

## Search the web

```bash
uv run ~/.claude/skills/web/web.py search "python 3.15 new features" -n 5
uv run ~/.claude/skills/web/web.py search "query" -p exa,parallel --mode all
```

## Read a page as markdown

```bash
uv run ~/.claude/skills/web/web.py read "https://example.com/page"
uv run ~/.claude/skills/web/web.py read "https://example.com/page" --main-only -o page.md
uv run ~/.claude/skills/web/web.py read "https://example.com/page" --max-chars 20000
```

`markdown` is an alias of `read`.

A result counts as a failure when it has fewer than 30 words (change with `--min-words`) or when it looks like a block or captcha page. On a failure, the script tries the next provider.

When a site blocks all normal providers, use ZenRows or Scrapfly with the anti-bot bypass:

```bash
uv run ~/.claude/skills/web/web.py read "https://hard-site.com" -p zenrows,scrapfly --unblock --render
```

`--unblock` can cost many Scrapfly credits. `--scrapfly-budget` sets the maximum (default 30).

## Other commands

These commands use one provider only.

```bash
# Screenshot (Firecrawl)
uv run ~/.claude/skills/web/web.py screenshot "https://example.com" -o page.png

# Structured data with a JSON schema (Firecrawl, about 5 credits)
uv run ~/.claude/skills/web/web.py extract "https://example.com/product" --schema schema.json --prompt "Get the product details"

# Crawl a docs site (Firecrawl, 1 credit per page: keep --limit low)
uv run ~/.claude/skills/web/web.py crawl "https://docs.example.com" --limit 20 -o ./docs

# PDF (Context.dev, 1 credit per PDF). Use --tables to keep tables (Firecrawl, about 1 credit per page)
uv run ~/.claude/skills/web/web.py pdf "https://arxiv.org/pdf/1706.03762" -o paper.md
```

For a PDF URL, use `pdf`, not `read`.

## Cost control

- Every call goes into `~/.claude/skills/web/logs/usage.jsonl` (provider, command, target, result, cost). The log has no keys.
- To count the calls for each provider:

```bash
uv run ~/.claude/skills/web/web.py usage --days 7
```

- Use `--mode all` only when the user asks for a comparison or when one provider is not enough.
- Firecrawl `crawl` and Scrapfly `--unblock` are the most expensive commands. Use them only when necessary.
