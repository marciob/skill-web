# Web skill

An agent skill that gives Claude Code, Codex and Antigravity (`agy`) one command for web search and page reading through **twelve providers**, with automatic fallback.

Firecrawl-style APIs each have a free tier. Alone, each tier is small. Together, they give a large free volume. This skill puts them behind one script: when one provider fails, runs out of credits or returns a block page, the script tries the next one.

| Provider | Search | Read | Free tier / cost |
|---|---|---|---|
| [Keenable](https://keenable.ai) | yes | yes | 100,000 free requests each month |
| [You.com](https://you.com/api) | yes | yes | $100 free credit for new accounts |
| [Linkup](https://linkup.so) | yes | yes | $20 free each month with a work email, `--render` for JavaScript pages |
| [Parallel](https://parallel.ai) | yes | yes | cheap, good search excerpts |
| [Exa](https://exa.ai) | yes | yes | cheap page contents, finds official sources |
| [Tavily](https://tavily.com) | yes | yes | 1,000 free credits each month |
| [Jina Reader](https://jina.ai/reader) | yes | yes | 10M free tokens on a new key (non-commercial) |
| [Context.dev](https://context.dev) | yes | yes | 1 credit per search, page or PDF |
| [Firecrawl](https://firecrawl.dev) | yes | yes | 1,000 free credits each month, then the most expensive |
| [ZenRows](https://zenrows.com) | - | yes | 5,000 free credits each month, anti-bot with `--unblock` |
| [Crawl4AI](https://github.com/unclecode/crawl4ai) | - | yes | free, runs a local browser, no key |
| [Scrapfly](https://scrapfly.io) | - | yes | hard sites, `--unblock` and `--render` |

"Search" and "Read" show what this skill uses. ZenRows also sells a separate Google SERP product, which this skill does not use. Crawl4AI and Scrapfly have no web search: Crawl4AI is a crawler, and Scrapfly search only queries pages from your own crawls.

Free tiers change often (checked in December 2026). Check each provider's pricing page.

## How it works

- **Fallback (default).** The script tries the providers in order and stops at the first success. The default order puts free and cheap providers first. Providers without a key are skipped.
- **A failure** is an HTTP error (for example, no credits left), an empty result, a page with fewer than 30 words, or a page that looks like a captcha or block page.
- **All mode** (`--mode all`) runs every provider at the same time and shows each result. Use it to compare providers.
- **Usage log.** Every call goes into `logs/usage.jsonl` next to the script: provider, command, target, result, cost. Keys are never written. `web.py usage` counts the calls for each provider.

## Install

Requirements: [uv](https://docs.astral.sh/uv/). The script declares its own Python dependencies (PEP 723), so `uv run` installs them.

```bash
git clone https://github.com/marciob/skill-web.git
cd skill-web
bash scripts/install-local.sh --claude   # or --codex, or --agents for Antigravity (~/.agents/skills)
cp .env.example ~/.env                   # if you do not have ~/.env yet; else append the lines
```

Fill in the keys you have. You do not need all of them. One key, or none (Crawl4AI only), is enough to start.

Check which providers are ready:

```bash
uv run ~/.claude/skills/web/web.py providers
```

## Use

The agent calls the skill by itself when the built-in web tools fail. You can also run it directly:

```bash
# Search
uv run ~/.claude/skills/web/web.py search "python 3.15 new features" -n 5

# Read a page as markdown
uv run ~/.claude/skills/web/web.py read "https://example.com/page" --main-only

# Choose providers, in order
uv run ~/.claude/skills/web/web.py read "https://example.com" -p jina,exa

# Compare providers
uv run ~/.claude/skills/web/web.py search "query" -p exa,parallel,tavily --mode all

# Hard sites
uv run ~/.claude/skills/web/web.py read "https://hard-site.com" -p zenrows,scrapfly --unblock --render

# Single-provider commands
uv run ~/.claude/skills/web/web.py screenshot "https://example.com" -o page.png      # Firecrawl
uv run ~/.claude/skills/web/web.py extract URL --schema schema.json                 # Firecrawl
uv run ~/.claude/skills/web/web.py crawl "https://docs.example.com" --limit 20 -o ./docs  # Firecrawl
uv run ~/.claude/skills/web/web.py pdf "https://arxiv.org/pdf/1706.03762" -o paper.md   # Context.dev

# Calls per provider in the last 7 days
uv run ~/.claude/skills/web/web.py usage --days 7
```

To change the default order, edit `DEFAULT_ORDER` at the top of `web/web.py`.

See [`web/SKILL.md`](web/SKILL.md) for the full instructions the agent reads.

## Add a provider

1. Add the key name to `KEYS` and a line to `COST_NOTE`.
2. Write a search adapter (`s_<name>`, returns a list of `{title, url, snippet}` and a cost string) and/or a read adapter (`r_<name>`, returns title, markdown and a cost string).
3. Register it in `SEARCH` and/or `READ`, and put it in `DEFAULT_ORDER`.

Pull requests are welcome.

## License

MIT
