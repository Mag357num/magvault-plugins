# Codex Reset

Open the dashboard to check remaining usage, local reset times and reset credits.
It uses the window lengths reported by Codex, typically five hours and seven days.
The countdown runs locally. Reaching zero does not confirm that usage is available
again. Refresh for a new reading. Automatic checks default to every five minutes
and pause while the page is hidden. You can also choose one minute or manual checks.

## Requirements and data flow

- Requires Python 3 and a signed-in Codex CLI in the workspace. Declared permissions are empty.
- The argument-free MCP tool `codex_rate_limits` starts `codex app-server` over
  standard input and output. It sends `initialize`, `initialized`, then
  `account/rateLimits/read` with a shared seven-second deadline.
- Codex manages its own sign-in and may contact its service. The plugin makes no
  HTTP requests, reads no credentials and never redeems credits. It discards raw
  diagnostics, account IDs, credit IDs, free-text descriptions and unrecognized fields.
- The tool exposes `rateLimitResetCredits` as `resetCredits`. Only `availableCount`
  is required. Credit rows can be omitted or capped. Historical counts stay
  unknown unless supplied. Unknown bucket names get generic labels.

## Optional daily prediction

A publisher that verifies a signed startup announcement can export a single
projection to `~/.cache/magvault/codex-reset-forecast.json` in this workspace.
The plugin checks the local schema and freshness only. It cannot authenticate
the publisher or read the announcement feed. The page labels this a local
estimate and keeps it separate from the reset times reported by Codex.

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
Missing, invalid and stale projections leave the prediction panel on standby.

## Verification

Run from the plugin directory. The second command checks the live response
shape without printing account details.

```sh
python3 -B -m unittest -v
CODEX_RESET_LIVE=1 python3 -B -m unittest -v test_server.LiveTests
```
