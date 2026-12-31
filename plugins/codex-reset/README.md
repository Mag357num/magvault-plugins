# Bonus Reset Forecast

Aggregate official bonus quota resets, extra reset credits, promotional boosts
and outage compensation alerts across Codex (OpenAI), Antigravity (Google) and
Claude (Anthropic) together with recurring natural resets and subscription
expiry dates for signed-in T3 Code / local CLI accounts inside one unified
split-pane reset calendar.

Filter out any provider or individual account directly from the top rail, view
bilingual source cards and tracked official sources alongside the calendar, and
add or edit local subscription expiry notes via plugin view state without
uploading any data.

Automatic checks run every five minutes by default and pause while the page is
hidden. You can select 15 minutes, 30 minutes or manual refresh instead.

## Requirements and data flow

- Requires Python 3. Declared permissions are empty.
- The MCP tool `codex_rate_limits` is strictly read-only. It reads the public
  MagVault bonus reset feed and filters official Claude, OpenAI and Google
  Cloud status incidents for quota, rate-limit, billing and capacity events
  over HTTPS. Public results are cached for three minutes; manual refresh
  passes `force: true` to skip the cache.
- Discovers enabled accounts from `~/.t3/userdata/settings.json` (falling back
  to local `~/.codex`, `~/.claude` and `~/.gemini` when T3 Code is absent):
  - **OpenAI Codex**: queries `codex app-server` `account/rateLimits/read` for
    5h/7d natural resets and reads `chatgpt_subscription_active_until` locally
    from `auth.json` `id_token`.
  - **Antigravity / Google**: runs `agy usage --json` in an isolated temporary
    directory for `gemini` and `3p` 5h/weekly reset timestamps.
  - **Anthropic Claude Code**: reads local non-PII plan metadata and calls the
    official read-only `/api/oauth/usage` endpoint with the local OAuth token
    in memory only (3-minute cache invalidated on credential file change).
- Raw emails, tokens, UUIDs, account IDs and filesystem paths are never
  returned across the MCP boundary or stored in view state.

## Optional local forecast file

A publisher that verifies a signed startup announcement can export a single
projection to `~/.cache/magvault/codex-reset-forecast.json` in this workspace.
The plugin checks the local schema and freshness only.

```json
{
  "schemaVersion": 1,
  "publishedAt": "2027-01-15T00:00:00Z",
  "predictedAt": "2027-01-15T12:00:00Z",
  "expiresAt": "2027-01-16T00:00:00Z"
}
```

The file must belong to the current user, be at most 4 KiB, have one link and
deny group and public writes. Symlinks are ignored. Set
`CODEX_RESET_FORECAST_FILE` to an absolute path to use a different file.

## Verification

```sh
python3 -B -m unittest -v
CODEX_RESET_LIVE=1 python3 -B -m unittest -v test_server.LiveTests
```
