<!--
感谢向 MagVault 开源插件社区贡献插件！
请按下方模板填写信息；如为非插件改动（文档、脚本、CI 等），可精简不适用项。
详细规范见 README.md：https://github.com/Mag357num/magvault-plugins/blob/main/README.md
-->

## 变更类型 / Change Type

- [ ] 新增插件（New plugin）
- [ ] 更新已有插件（Update existing plugin，已提高 `plugin.json` 版本号）
- [ ] 文档 / 脚本 / 仓库维护（Docs / Scripts / Maintenance）

## 插件概览 / Plugin Overview

| 项目 | 说明 |
| --- | --- |
| 插件名称与版本 | `name` / `version` |
| 运行位置 (`kind`) | `guest`（工作环境内，推荐） / `host`（本机） |
| 适用平台 | macOS / Windows / Linux（如按目标分包，注明 `targets/` 目录） |
| 能力形态 | MCP 工具 (`contributes.mcpServers`) / 扩展页面 (`contributes.views`) / 桌面应用 (`contributes.desktopApps`) |
| 声明权限 (`permissions`) | `[]` 或列出具体权限 |
| 所属分类 (`categories`) | 1~3 个有效分类 |
| 上游开源项目与许可 | 如适用，填写项目名、版本与 SPDX 许可证；自研填“无” |

### 功能说明、隔离边界与数据流向

<!--
请简述插件解决的问题、提供的工具/页面/桌面应用，以及：
1. 选择 `guest` 或 `host` 的理由（优先使用 `guest` 零权限；若申请 `host` 或高危权限请说明必要性）；
2. 前置运行环境依赖与启动方式（`launcher.py` + `pylock.json` / 锁定版本 `npx` / `uvx` 等）；
3. 数据流向（是否联网、访问哪些精确域名、是否读取/写入本机或项目文件）。
-->

## 运行效果图 / Runtime Screenshots or Demo

<!--
【新增插件或涉及界面/交互变更的 PR 必填】
请直接将截图、GIF 或短录屏拖入本 PR 描述框上传（或在 MagVault 内一键发布时附带截图）：
- 请勿把效果图提交进 `plugins/`、`targets/` 或 `dist/` 目录，避免增大插件压缩包体积。
- 上传前请遮盖账号、令牌、密钥、代理配置、本机敏感路径等隐私信息。

建议附带以下画面：
1. 插件在 MagVault「插件」页面成功加载的状态；
2. MCP 工具：在工作环境中实际调用工具并产出效果的画面（主机插件建议附带授权确认弹窗或实际效果）；
3. 扩展页面 / 桌面应用：工作台侧栏页面、浮窗或桌面应用的真实界面效果。

如为纯文档/脚本维护或确无可见运行效果的改动，请在此说明原因。
-->

## 测试与验证 / Testing & Verification

- **实测环境**：<!-- 例：Windows 11 (x64) / macOS 15.x (arm64) / Ubuntu 24.04 (x64) -->
- **自动检查**：
  - [ ] `python3 scripts/build.py --check` 通过
  - [ ] `python3 -m unittest discover -s scripts -p "test_*.py" -v` 通过
  - [ ] 插件自带单元测试 / 冒烟测试通过（如有，请补充命令与结果）
- **端到端验证**：<!-- 简述在 MagVault 中安装、加载、调用工具或打开页面的实测步骤与结果 -->
- **尚未实测的范围**：<!-- 明确注明未实机测试的系统、架构或场景，便于评审接续核对 -->

## 提交前自查清单 / Checklist

- [ ] 已在 PR 描述中附带插件的**真实运行效果图**（截图 / GIF / 录屏），并已遮盖敏感信息
- [ ] 效果图仅展示在 PR 描述中，未提交进 `plugins/`、`targets/` 或 `dist/` 目录
- [ ] 已在根目录 `authors.json` 登记插件名与作者署名
- [ ] 已在插件目录（含各 `targets/` 目录）提供覆盖全部 15 种界面语言的 `i18n.json`，且 `plugin.json` 保持简洁英文
- [ ] `permissions` 如实且最小化声明，`categories` 填写 1~3 个有效分类
- [ ] 清单、工具说明、`i18n.json` 与文档采用中性工程表述，不含内部环境保留词与个人密钥/本地路径
- [ ] 运行时不下载未锁定代码（外部依赖已按要求锁定版本与哈希），并已关闭上游默认遥测/统计
- [ ] 基于开源项目的插件已附上游 `LICENSE`、`source.json` 与说明数据流向及依赖的 `README.md`
- [ ] 修改已有插件时已提高 `plugin.json` 版本号（并按需清理不再保留的旧版 `dist/` 归档）
- [ ] 已运行 `python3 scripts/build.py` 更新 `dist/` 与 `index.json` 并随本次 PR 一并提交（经由 MagVault 一键提交时由受控 CI 自动生成）
- [ ] 同意以本仓库 [MIT 许可](https://github.com/Mag357num/magvault-plugins/blob/main/LICENSE) 发布本次提交的插件代码
