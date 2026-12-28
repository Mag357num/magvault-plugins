# MagVault 开源插件社区 (`magvault-plugins`)

这里收录 **MagVault** 官方与社区贡献的开源插件。所有插件均采用标准 **MCP + 沙箱扩展页面 / 桌面应用清单** 格式，经过自动化安全校验与 Pull Request 人工审核后发布，供全体 MagVault 用户在「插件市场」中一键安装。

## 目录结构

```text
magvault-plugins/
├── plugins/<name>/        跨平台插件源码（plugin.json、i18n.json、图标与程序文件）
├── targets/<os>-<arch>/   按系统与架构分包的原生实现（可选）
├── authors.json           插件署名映射表（官方维护者与社区作者）
├── dist/                  确定性打包生成的不可变 .tar.gz 归档
├── index.json             客户端读取的市场索引（由脚本生成，勿手工编辑）
└── scripts/               打包校验、发布同步与零遥测下载统计脚本
```

## 已收录首批官方插件

| 插件 | 分类 | 运行位置 | 权限 | 说明 |
| --- | --- | --- | --- | --- |
| [`gitfourchette-app`](plugins/gitfourchette-app) | `developer` | 工作环境内 (`guest`) | 无 | 安装并运行轻量级开源 Qt Git 图形客户端 GitFourchette |
| [`ip-quality`](plugins/ip-quality) | `network` | 工作环境内 (`guest`) | 无 | 极简扩展页面，在隔离内置浏览器中一键打开 `ip.net.coffee` 出口 IP 检测页 |
| [`orca-app`](plugins/orca-app) | `developer` | 工作环境内 (`guest`) | 无 | 安装并运行官方 Orca 桌面 IDE，支持多工作树并行协作 |
| [`perf-hud`](plugins/perf-hud) | `system` | 工作环境内 (`guest`) | 无 | 可拖动半透明性能浮窗，实时监控资源阻塞、磁盘延迟与各应用帧率/P95 |
| [`t3code-app`](plugins/t3code-app) | `developer` | 工作环境内 (`guest`) | 无 | 安装并运行官方 T3 Code 桌面应用，支持原生登录回调与一键更新 |

## 如何贡献插件

### 方式一：通过 GitHub Pull Request 提交（开发者）

1. Fork 本仓库，在 `plugins/<your-plugin>/` 下放入 `plugin.json`（简洁英文）、覆盖全部 **15 种界面语言** 的 `i18n.json`、图标、源码与 `README.md`。
2. 在根目录 `authors.json` 登记插件名与你的 GitHub 用户名（如 `"my-plugin": "your-github-id"`）。
3. 本地运行构建与校验：
   ```bash
   python3 scripts/build.py
   python3 scripts/build.py --check
   python3 -m unittest discover -s scripts -p "test_*.py" -v
   ```
4. 将 `plugins/`、`authors.json`、`dist/`、`index.json` 一并提交，按 [PR 模板](.github/PULL_REQUEST_TEMPLATE.md) 发起 Pull Request，并在 PR 描述中直接拖入脱敏后的**真实运行效果图**（勿将效果图提交进仓库目录）。
5. 修改已发布插件时必须提高 `plugin.json` 版本号；已发布版本的 `dist/*.tar.gz` 归档不可篡改。

### 方式二：在 MagVault 内一键开发并发布（零 Git）

MagVault 工作台将支持「制作我的插件 → 本地安装试跑 → 一键发布到插件社区」：无需了解 Git 命令，提交网关会自动在本仓库发起标准 Pull Request 并由受控 CI 完成打包与检查，审核与合并流程与开发者 PR 完全一致。

## 安全与质量门禁

每个 Pull Request 均会自动运行 `.github/workflows/check.yml` 并经 `@Mag357num` 人工审核：

- **最小权限与隔离优先**：优先采用 `guest` 零权限插件；申请 `host` 或系统权限须充分说明理由与数据流向。
- **确定性依赖与零遥测**：外部依赖须锁定精确版本与哈希，关闭上游默认遥测，压缩包 ≤ 20 MiB、解压 ≤ 100 MiB、文件数 ≤ 2000 且禁止符号链接。
- **中性工程表述与隐私防泄密**：自动扫描内部环境保留词、非中性用语及意外残留的 API Key、私钥或本机绝对路径。
- **零遥测下载统计**：合并后由 GitHub Actions 自动镜像至 `packages` Release 并周期性汇总 `stats.json`。

## 许可证

本仓库工具脚本与官方自研插件采用 [MIT License](LICENSE) 发布；各桌面应用插件在运行时直接从对应厂商官方渠道下载安装，具体桌面应用遵循其各自上游许可证。
