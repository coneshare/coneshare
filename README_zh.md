[English](./README.md) | 中文

![Coneshare logo](https://raw.githubusercontent.com/coneshare/coneshare/refs/heads/main/coneshare_logo.png)

[![Build CI](https://github.com/coneshare/coneshare/actions/workflows/build-ci.yml/badge.svg)](https://github.com/coneshare/coneshare/actions/workflows/build-ci.yml)
[![Ask DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/coneshare/coneshare)
[![MIT License](https://img.shields.io/badge/license-MIT-green.svg)](https://opensource.org/licenses/MIT)
[![Documentation](https://img.shields.io/badge/docs-coneshare-blue)](https://docs.coneshare.com/en/)

# Coneshare

Coneshare 是开源、可自托管的企业敏感文件受控外发与虚拟数据室（VDR）平台（DocSend 开源替代），把报价单、技术方案、图纸和尽调文件留在自有服务器，对方用浏览器即可安全查看，不按人头收费。

支持直接上传至自有服务器本地磁盘，或从 Nextcloud、Google Drive、Dropbox 按需导入。在此基础上提供虚拟数据室、邮箱白名单、后台直写动态水印、保密协议（NDA）签署、逐页阅读时长统计、视频流预览，以及面向 ChatGPT、Claude、Gemini 等 AI 客户端的远程 MCP 服务。

[快速部署](https://github.com/coneshare/coneshare-compose) · [在线演示 Demo](https://www.coneshare.com/zh/demo) · [应用场景](https://www.coneshare.com/zh/solutions) · [文档 (EN)](https://docs.coneshare.com/en/) · [部署与托管服务](https://www.coneshare.com/zh/pricing) · [讨论区](https://github.com/orgs/coneshare/discussions)

> 已入选阮一峰[《科技爱好者周刊》第 424 期](https://www.ruanyifeng.com/blog/2026/12/weekly-issue-424.html)推荐。

如果这个项目对您有帮助，欢迎给仓库点个 Star，或加入 Coneshare 管理员交流 QQ 群：`1129742148`。

### 典型应用场景

- **报价单与技术方案外发**：同一项目数据室按链接独立隐藏报价单，技术群看方案、商务群看全套；在线预览与下载 PDF 均带访客动态水印，并记录逐页停留时长。
- **并购尽调与合规行业交付**：面向律所、审计、医药研发与金融团队，按外部机构隔离目录权限，支持邮箱白名单与保密协议（NDA）签署，文档全部留在自有服务器。
- **融资路演与高密内部传达**：外发商业计划书（BP）、董事会材料或高密制度文档时，实时掌握翻阅进度与转发轨迹，项目结束一键收回链接。

### 产品预览

| 动态水印与报价单在线预览 | 一室多链与目录权限隔离 |
| :---: | :---: |
| ![动态水印与报价单在线预览](./portal/public/screenshots/hero-zh-1-watermark.png) | ![一室多链与目录权限隔离](./portal/public/screenshots/hero-zh-2-dataroom.png) |
| **逐页阅读时长与访客分析** | **远程 MCP（ChatGPT / Claude / Gemini / Cursor）** |
| ![逐页阅读分析](./portal/public/screenshots/hero-zh-4-analytics.png) | ![远程 MCP Server](./portal/public/screenshots/agent-poster.jpg) |

<p align="center">
  <em>▶ <a href="https://assets.coneshare.com/coneshare-walkthrough-v1.mp4"><strong>点击观看 2 分钟产品演示视频</strong></a></em>
</p>

---

## 方案对比

| | Coneshare（开源自建） | DocSend（闭源 SaaS） | Papermark（云版 / 免费自托管版） |
| :--- | :--- | :--- | :--- |
| **开源版包含虚拟数据室（VDR）** | 包含 | 闭源付费 | 免费自托管版不含 Data Rooms |
| **动态水印与保密协议（NDA）签署** | 包含 | 仅高阶套餐 | 商业用途或完整 VDR 需付费授权 |
| **团队席位与外部访客** | 不限人数 | 按席位收费（`$180/月` 起 + `$60/人/月`） | 云版按席位收费 |
| **数据主权与存储位置** | 自有服务器 | 第三方云端 | 云版为第三方托管；商用自建 VDR 需购买授权 |

### 社区定制案例

已有开发团队与系统集成商基于 Coneshare 的开源代码进行二次开发：

- 沙特的一家方案商基于它做白标定制，用于当地医疗诊所的文档协作与文件收集，满足 PDPL 数据本地化要求。
- 一家碳信用团队将其改造为投资人尽调门户，把受控文档与外部实时遥测页面结合在一起。
- 也有分支用于投融资与并购交易评估，加入保密协议（NDA）签署、水印和逐页访问追踪。

---

## 部署与托管服务

开源版免费使用，不限制成员和访客数。如果不想自己折腾服务器、SSL、SMTP 和视频转码，我们也提供官方交付与托管服务。国内企业支持对公转账、签署正式采购合同并开具增值税发票，同步欢迎系统集成商（ISV）项目集成与二开合作（海外客户支持 PayPal / 信用卡及跨境电汇）。

| 服务 | 价格（RMB） | 适用对象 | 包含内容 |
| :--- | :--- | :--- | :--- |
| **私有化部署服务** | `¥1,999` 一次性 | 想快速上线的企业与团队 | 1 到 2 个工作日内完成阿里云 / 腾讯云或独立 VPS 部署、域名与 SSL/SMTP 配置、存储与水印调优、1 次管理员培训，以及 14 天排障保障 |
| **专属私有云托管** | `¥1,490 / 月`（3 个月起 `¥4,470`）或 `¥14,900 / 年` | 咨询、律所、医药研发及 B2B 团队 | 部署在您自己的云账号内，包含安全更新、备份检查与 1 个工作日内邮件技术支持 |
| **按需技术支持与集成商合作** | `¥1,000 / 小时`（或按项目报价） | 正在自建、二开或集成交付的工程团队与系统集成商 | 提供排障、性能调优、架构审查、升级指导及系统集成商项目合作支持 |

完整方案与成本对比见 [coneshare.com/zh/pricing](https://www.coneshare.com/zh/pricing)，也可直接发邮件至 [dev@coneshare.com](mailto:dev@coneshare.com?subject=Coneshare%20Setup%20%2F%20Hosting%20Inquiry)。

---

## 工作原理

Coneshare 运行在您自己的基础设施之上：

- 支持从 Nextcloud、Google Drive 或 Dropbox 导入，或直接从浏览器上传文件。
- Coneshare 提供：
  - 虚拟数据室与多媒体预览
  - 访问控制与链接权限
  - 文档参与度追踪
  - Webhook 与工作流自动化

在保持现有存储工作流的同时，获得访问控制、虚拟数据室与参与度分析能力。

---

## 功能特性

### 虚拟数据室与媒体预览
- 将文档和多媒体整理在结构化的数据室中。
- PDF 渲染与安全视频流式传输。
- 内联查看器，方便在相关项目之间切换浏览。

### 访问控制
- 密码保护、链接有效期、邮箱白名单与收信验证、保密协议（NDA）签署。
- 下载限制与后台直写动态水印（在线预览与下载 PDF 均保留访客邮箱、IP 与访问时间）。

### 分析与参与度追踪
- 实时追踪浏览、回访、下载与链接转发轨迹。
- 查看逐页阅读时长与视频播放指标。

### 自动化与 Webhook
- 链接事件的 Slack 与 Webhook 通知。
- 根据访客行为触发自动化操作。

### 基础设施、隐私与国际化
- 完全自托管于您自己的服务器或私有云中。
- 提供英语、简体中文、俄语、德语、法语与荷兰语支持（`en`、`zh-hans`、`ru`、`de`、`fr`、`nl`）。

---

## AI Agents 与远程 MCP

您可以通过远程 Model Context Protocol (MCP) 端点（`/mcp/sse`）将网页端 AI 助手（ChatGPT、Gemini、Claude.ai 等）以及 CLI 和桌面编程工具（Claude Code、Cursor、Codex、Antigravity 等）接入 Coneshare 工作区。Coneshare MCP 内置的工具支持保存 AI 对话、管理数据室、生成受控或带水印的分享链接，以及查看访问统计。

- 网页端 AI 客户端通过 OAuth 2.1 登录授权，默认仅开放读写文档与分享能力，拦截删除、后台管理及访客隐私明细接口。
- CLI 与桌面客户端使用在控制台生成的分级 API Key 接入。

完整连接方式、演示视频与工具列表请见 [`mcp-server/README.md`](./mcp-server/README.md)，也可查看 [Coneshare AI & MCP 介绍页](https://www.coneshare.com/zh/agents) 和 [MCP 文档](https://docs.coneshare.com/en/mcp-server/)。

---

## 支持的集成

Coneshare 可连接：

- Nextcloud（自托管）
- Google Drive
- Dropbox

更多存储连接器正在开发中。

---

## 部署（自托管）

生产环境部署请使用 [coneshare-compose 仓库](https://github.com/coneshare/coneshare-compose)。

---

## 本地开发

如需在本地运行代码库以进行开发或参与贡献：

### 从源码构建

```bash
git clone git@github.com:coneshare/coneshare.git
cd coneshare
cp .env.template .env
make build
make up
make migrate
```

### 首次运行验证清单

执行 `make up` 和 `make migrate` 后，在配置存储集成之前验证本地服务：

- 前端可通过 [http://localhost:5173](http://localhost:5173) 访问
- API 可通过 [http://localhost:8000/api/v1/](http://localhost:8000/api/v1/) 访问
- 核心服务已启动（`backend`、`frontend`、`core`、`redis`、`celery`）
- 本地文件持久化在 `docker-compose.yml` 中定义的数据卷下
- 冒烟测试：
  - 上传一个文档
  - 创建一个分享链接
  - 在隐私/无痕浏览器窗口中打开链接，确认查看权限正常

### 首次安装故障排除

- `.env` 与 `SITE_DOMAIN` 不匹配：
  - 确认已从 `.env.template` 复制创建 `.env`，且 `SITE_DOMAIN` 与本地访问地址一致。
- Backend 无法连接 `core` 服务：
  - 检查 `docker-compose.yml` 中的服务名与端口，并查看 backend 和 core 日志中的连接错误。
- Redis 或 Celery 异常（后台任务未执行）：
  - 确认 `redis` 和 `celery` 容器均已运行，并检查 Celery worker 日志。
- 存储权限问题：
  - 确认挂载的存储目录存在且容器进程具有写入权限。
- 排查优先关注：
  - 在仓库根目录运行 `make logs`，优先检查 `backend`、`core` 和 `celery` 的报错信息。

---

## 架构

![Coneshare architecture diagram](./docs/assets/readme/architecture-v1.3.png)

Coneshare 由四个主要服务组成：

* `backend/`: Django 与 DRF API、Celery 以及用于后台任务的 Redis
* `core/`: 用于文件分发与媒体流式传输的 Go 服务
* `frontend/`: React 与 Vite Web 应用
* `mcp-server/`: 用于 AI Agent 与智能助手集成的 FastMCP 远程服务器

技术参考：

* [Technology Stack](docs/strategy/coneshare-techstack.md)
* [Open API Reference](docs/strategy/coneshare-open-api.md)

---

## 参与贡献

欢迎参与贡献。详情请参阅 [CONTRIBUTING.md](CONTRIBUTING.md) 了解行为准则和 PR 提交流程。

## 贡献者

<!-- ALL-CONTRIBUTORS-LIST:START - Do not remove or modify this section -->
<!-- prettier-ignore-start -->
<!-- markdownlint-disable -->
<table>
  <tbody>
    <tr>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/xiez"><img src="https://avatars.githubusercontent.com/u/1459699?v=4?s=100" width="100px;" alt="Justin Zheng"/><br /><sub><b>Justin Zheng</b></sub></a><br /><a href="https://github.com/coneshare/coneshare/commits?author=xiez" title="Code">💻</a> <a href="https://github.com/coneshare/coneshare/commits?author=xiez" title="Infrastructure (Hosting, Build-Tools, etc)">🚇</a> <a href="https://github.com/coneshare/coneshare/commits?author=xiez" title="Documentation">📖</a> <a href="https://github.com/coneshare/coneshare/commits?author=xiez" title="Design">🎨</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/jamesramsay"><img src="https://avatars.githubusercontent.com/u/1191554?v=4?s=100" width="100px;" alt="James Ramsay"/><br /><sub><b>James Ramsay</b></sub></a><br /><a href="https://github.com/coneshare/coneshare/commits?author=jamesramsay" title="Code">💻</a> <a href="https://github.com/coneshare/coneshare/commits?author=jamesramsay" title="Tests">⚠️</a> <a href="https://github.com/coneshare/coneshare/issues?q=author%3Ajamesramsay" title="Bug reports">🐛</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/mfriedewald"><img src="https://avatars.githubusercontent.com/u/12811724?v=4?s=100" width="100px;" alt="Matthias Friedewald"/><br /><sub><b>Matthias Friedewald</b></sub></a><br /><a href="https://github.com/coneshare/coneshare/commits?author=mfriedewald" title="Code">💻</a> <a href="https://github.com/coneshare/coneshare/commits?author=mfriedewald" title="Tests">⚠️</a> <a href="https://github.com/coneshare/coneshare/issues?q=author%3Amfriedewald" title="Bug reports">🐛</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/KeizerDev"><img src="https://avatars.githubusercontent.com/u/4026917?v=4?s=100" width="100px;" alt="KeizerDev"/><br /><sub><b>KeizerDev</b></sub></a><br /><a href="https://github.com/coneshare/coneshare/commits?author=KeizerDev" title="Code">💻</a> <a href="https://github.com/coneshare/coneshare/commits?author=KeizerDev" title="Translation">🌍</a> <a href="https://github.com/coneshare/coneshare/commits?author=KeizerDev" title="Tests">⚠️</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/tomelliot"><img src="https://avatars.githubusercontent.com/u/3267684?v=4?s=100" width="100px;" alt="Tom Elliot"/><br /><sub><b>Tom Elliot</b></sub></a><br /><a href="https://github.com/coneshare/coneshare/commits?author=tomelliot" title="Code">💻</a> <a href="https://github.com/coneshare/coneshare/commits?author=tomelliot" title="Tests">⚠️</a> <a href="https://github.com/coneshare/coneshare/issues?q=author%3Atomelliot" title="Bug reports">🐛</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/pagatino-afk"><img src="https://avatars.githubusercontent.com/u/256631749?v=4?s=100" width="100px;" alt="Agatino Platania"/><br /><sub><b>Agatino Platania</b></sub></a><br /><a href="https://github.com/coneshare/coneshare/commits?author=pagatino-afk" title="Code">💻</a> <a href="https://github.com/coneshare/coneshare/commits?author=pagatino-afk" title="Tests">⚠️</a> <a href="https://github.com/coneshare/coneshare/issues?q=author%3Apagatino-afk" title="Bug reports">🐛</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/Industry"><img src="https://avatars.githubusercontent.com/u/413149?v=4?s=100" width="100px;" alt="Industry"/><br /><sub><b>Industry</b></sub></a><br /><a href="https://github.com/coneshare/coneshare/commits?author=Industry" title="Code">💻</a> <a href="https://github.com/coneshare/coneshare/commits?author=Industry" title="Tests">⚠️</a> <a href="https://github.com/coneshare/coneshare/issues?q=author%3AIndustry" title="Bug reports">🐛</a></td>
    </tr>
    <tr>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/kta1kri"><img src="https://avatars.githubusercontent.com/u/77656895?v=4?s=100" width="100px;" alt="kta1kri"/><br /><sub><b>kta1kri</b></sub></a><br /><a href="https://github.com/coneshare/coneshare/issues?q=author%3Akta1kri" title="Bug reports">🐛</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/EbukaOgbuefi7"><img src="https://avatars.githubusercontent.com/u/372964600?v=4?s=100" width="100px;" alt="EbukaOgbuefi7"/><br /><sub><b>EbukaOgbuefi7</b></sub></a><br /><a href="https://github.com/coneshare/coneshare/commits?author=EbukaOgbuefi7" title="Code">💻</a> <a href="https://github.com/coneshare/coneshare/commits?author=EbukaOgbuefi7" title="Tests">⚠️</a></td>
    </tr>
  </tbody>
</table>

<!-- markdownlint-restore -->
<!-- prettier-ignore-end -->

<!-- ALL-CONTRIBUTORS-LIST:END -->

---

## 社区

* 文档: [https://docs.coneshare.com/en/](https://docs.coneshare.com/en/)
* 讨论区: [https://github.com/orgs/coneshare/discussions](https://github.com/orgs/coneshare/discussions)
* QQ 交流群（Coneshare 管理员交流群）: `1129742148`
* 邮箱: [dev@coneshare.com](mailto:dev@coneshare.com)

---

## 许可证

MIT License. 详情请参阅 [LICENSE](LICENSE)。

---

## 安全问题

关于安全问题，请联系 [dev@coneshare.com](mailto:dev@coneshare.com)。
