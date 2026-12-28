# IP Quality Check (`ip-quality`)

A minimal static sidebar view that opens `https://ip.net.coffee/claude/` inside the built-in isolated browser via `ui/openUrl`.

- **Execution location**: Workspace (`guest`), static view only (zero background processes, zero MCP servers)
- **Declared permissions**: None (`[]`)
- **Allowed URLs**: `https://ip.net.coffee/claude/`
- **Data flow**: The view itself cannot access the network; clicking the button asks the workbench to open the declared URL in the isolated browser using the active workspace network egress.
