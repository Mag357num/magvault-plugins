# T3 Code (`t3code-app`)

Installs and runs the official [T3 Code](https://github.com/pingdotgg/t3code) desktop application inside the isolated workspace environment with native login callback and one-click updates.

- **Execution location**: Workspace (`guest`)
- **Declared permissions**: None (`[]`)
- **Network & installation source**: Resolves the latest official Linux `.deb` release (and SHA-256 digest when published) directly from `github.com/pingdotgg/t3code/releases`.
- **Login callback**: Registers `t3code://` and `t3code-dev://` URI schemes for workspace browser sign-in handoff.
