# Orca (`orca-app`)

Installs and runs the official [Orca](https://github.com/stablyai/orca) desktop IDE inside the isolated workspace environment for working across multiple Git worktrees and parallel coding agents.

- **Execution location**: Workspace (`guest`)
- **Declared permissions**: None (`[]`)
- **Network & installation source**: Resolves the latest official Linux `.deb` release and its SHA-256 digest directly from `github.com/stablyai/orca/releases`.
- **Login callback**: Registers the `orca://` URI scheme for workspace browser sign-in handoff.
