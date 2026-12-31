# Reset Forecast

Aggregate official quota resets, reset credits, promotional boosts and outage
compensation across Codex (OpenAI), Antigravity (Google) and Claude (Anthropic)
together with recurring natural resets for signed-in T3 Code / local CLI
accounts inside one unified split-pane reset calendar.

Filter any provider or individual account directly from the top bar, read
bilingual source posts (with reply/quote chains, collapsible original English
text and links to X) beside the calendar, and enjoy fast two-phase loading
backed by local sanitized caching.

## Requirements and data flow

- Requires Python 3. Declared permissions are empty.
- The MCP tool `codex_rate_limits` is strictly read-only (`force`, `scope`:
  `all` | `public` | `accounts`).
- Declares an opt-in read-only background check (`future-resets` →
  `codex_reset_notifications`, app-only visibility) that checks public reset
  forecasts without probing local CLI accounts and returns structured
  notification entries (`dedupeKey`, `title`, `body`, `viewId`) for the host to
  rate-limit, deduplicate and display.
- Public reset history and active forecasts are fetched in parallel over HTTPS
  from AIHOT's documented anonymous read-only v1 JSON endpoints with `gzip`
  compression, `ETag` / `If-None-Match` conditional caching, 10-minute minimum
  TTL, `Retry-After` backoff on HTTP 429, and sanitized non-PII disk caching at
  `~/.cache/magvault/codex-reset-cache.json` (`0600`).
- Local account discovery reads `~/.t3/userdata/settings.json` (falling back to
  `~/.codex`, `~/.claude` and `~/.gemini` when T3 Code is absent) and refreshes
  slow local CLI probes asynchronously in the background after the public reset
  calendar paints:
  - **OpenAI Codex**: queries `codex app-server` `account/rateLimits/read` and
    reads `chatgpt_subscription_active_until` locally from `auth.json` `id_token`.
  - **Antigravity / Google**: runs `agy usage --json` in an isolated temporary
    directory with bounded concurrency.
  - **Anthropic Claude Code**: calls the official read-only `/api/oauth/usage`
    endpoint with the local OAuth token in memory only.
- Raw emails, tokens, UUIDs, account IDs and filesystem paths are never
  returned across the MCP boundary or persisted in cache/view state.

## Verification

```sh
python3 -B -m unittest -v
CODEX_RESET_LIVE=1 python3 -B -m unittest -v test_server.LiveTests
```
