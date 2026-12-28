# Performance HUD (`perf-hud`)

Provides a draggable translucent floating overlay (`presentation: "floating"`) showing live resource stalls (PSI), 60-second peaks, disk latency, and per-app CPU, memory, FPS, and frame-interval P95 telemetry inside the workspace.

- **Execution location**: Workspace (`guest`)
- **Declared permissions**: None (`[]`)
- **Network & data flow**: Strictly local to the workspace (`/proc` and workspace display telemetry); makes zero outbound network requests.
- **MCP visibility**: Telemetry tools are scoped to the HUD view (`visibility: ["app"]`) and do not clutter model tool lists.
