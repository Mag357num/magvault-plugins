# AI Quota Reset

Track Anthropic, OpenAI and Google quota updates, service incidents and daily
forecasts. A signed-in Codex CLI also provides personal usage, reset times and
reset credits. Countdowns run locally. Refresh to confirm a reset.

Automatic checks run every five minutes by default and pause while the page
is hidden. You can select 15 minutes, 30 minutes or manual refresh instead.

## Requirements and data flow

- Requires Python 3. Declared permissions are empty.
- The MCP tool `codex_rate_limits` reads a public quota feed and the Claude,
  OpenAI and Google Cloud status pages over HTTPS. These requests use fixed
  hosts, reject redirects and send no local usage data. Public results are
  cached for three minutes. Manual refresh passes `force: true` to skip the cache.
- Each check also tries `codex app-server` over standard input and output.
  It sends `initialize`, `initialized`, then `account/rateLimits/read` with a
  shared seven-second deadline. Codex manages sign-in. The plugin discards
  raw diagnostics, account IDs and credit IDs and never redeems credits.
- If the CLI is missing or signed out, public information stays available.
  If public sources are unavailable, the dashboard can still display local
  usage and the daily Google reset schedule.

## Optional daily prediction

A publisher that verifies a signed startup announcement can export a single
projection to `~/.cache/magvault/codex-reset-forecast.json` in this workspace.
The plugin checks the local schema and freshness only. It cannot authenticate
the file publisher. The page labels this a local forecast and keeps it
separate from the reset times reported by Codex.

The file must contain exactly these fields. Timestamps accept Unix seconds or
ISO 8601 with a time zone.

```json
{
  "schemaVersion": 1,
  "publishedAt": "2027-01-15T00:00:00Z",
  "predictedAt": "2027-01-15T12:00:00Z",
  "expiresAt": "2027-01-16T00:00:00Z"
}
```

The file must belong to the current user, be at most 4 KiB, have one link and
deny group and public writes. Symlinks are ignored. The prediction must still
be in the future and fall within a published validity period of at most 24 hours.
Missing, invalid and stale files are ignored. Set `CODEX_RESET_FORECAST_FILE`
to an absolute path to use a different file.

## Verification

Run from the plugin directory. The second command checks the live response
shape without printing account details.

```sh
python3 -B -m unittest -v
CODEX_RESET_LIVE=1 python3 -B -m unittest -v test_server.LiveTests
```
