# GitFourchette (`gitfourchette-app`)

Installs and runs the open-source lightweight Qt Git GUI client [GitFourchette](https://github.com/jorio/gitfourchette) (GPL-3.0) inside the isolated workspace environment.

- **Execution location**: Workspace (`guest`)
- **Declared permissions**: None (`[]`)
- **Network & installation source**: Resolves the latest release source archive from `github.com` (`codeload.github.com`) and installs required Debian Qt6/PyGit2 packages via the maintenance proxy.
- **Data retention**: Application settings and opened repositories stay in the workspace user profile when updating or uninstalling.
