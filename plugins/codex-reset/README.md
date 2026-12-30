# Bonus Quota Reset Forecast

Track upcoming non-natural bonus quota resets, extra reset credits, promotional
boosts and outage compensation alerts across OpenAI, Anthropic and Google.
Expired forecasts move to the history timeline and monthly calendar instead of
reappearing as active alerts. Countdowns run locally in your timezone.

Automatic checks run every five minutes by default and pause while the page is
hidden. You can select 15 minutes, 30 minutes or manual refresh instead.

## Requirements and data flow

- Requires Python 3. Declared permissions are empty.
- The MCP tool `codex_rate_limits` reads the public MagVault non-natural quota
  reset feed and filters official Claude, OpenAI and Google Cloud status
  incidents for quota, rate-limit, billing and capacity events over HTTPS.
  Requests use fixed hosts, reject redirects and send no local usage data.
  Public results are cached for three minutes. Manual refresh passes
  `force: true` to skip the cache.
- Optionally checks `codex app-server` over standard input and output
  (`initialize`, `initialized`, `account/rateLimits/read` within a shared
  seven-second deadline) to highlight available bonus reset credits and show
  routine personal windows inside a collapsed helper section. Codex manages
  sign-in. Raw diagnostics, account IDs and credit IDs are discarded, and the
  plugin never redeems credits.
- When no active or upcoming official extra reset is announced, the hero shows
  an honest empty state rather than substituting routine daily or rolling
  resets.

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
