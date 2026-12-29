# Service Marketplace (`service-marketplace`)

A minimal static sidebar view that opens the standalone MagVault Service Marketplace storefront inside the built-in isolated browser via `ui/openUrl`.

- **Execution location**: Workspace (`guest`), static view only (zero background processes, zero MCP servers)
- **Declared permissions**: None (`[]`)
- **Allowed URLs**:
  - `https://magvault-marketplace-preview.liuweining930905.workers.dev/`
  - `https://magvault-marketplace-preview.liuweining930905.workers.dev/p/gpt`
  - `https://magvault-marketplace-preview.liuweining930905.workers.dev/p/gemini`
  - `https://magvault-marketplace-preview.liuweining930905.workers.dev/p/claude`
  - `https://magvault-marketplace-preview.liuweining930905.workers.dev/s/studio`
- **Data flow**: The view itself cannot access the network; clicking a launch action asks the workbench to open the declared HTTPS URL in the isolated browser using the active workspace network egress. Orders never install plugins, grant permissions, or enable tools.
