# Stock Sentinel · A 股监控

[English](README.md) | **简体中文**

[![CI](https://github.com/hqh0421/stock-sentinel/actions/workflows/ci.yml/badge.svg)](https://github.com/hqh0421/stock-sentinel/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11-blue.svg)](docker/Dockerfile.local)

自托管的 A 股监控与决策支持系统：行情监控、策略回测、交易记账、绩效复盘，
以及一个基于 ReAct 模式的 AI 分析 Agent。本地 / 私有服务器运行，业务数据本地持久化；启用外部模型、行情源或消息推送时，按配置与对应服务交互。

> 仅供学习与研究，不构成任何投资建议。

![总览看板](screenshots/dashboard.png)

> 以下截图均为脱敏示例，不含任何真实持仓、自选、账户或密钥信息。

## 首次运行指引

1. 到 [Releases](https://github.com/hqh0421/stock-sentinel/releases) 下载
   `stock-sentinel-portable-win64-*.zip`，解压后双击 `start_portable.bat`（无需 Python / Docker）。
2. 首次运行会把随机登录口令打印在窗口里，用记事本打开解压目录的 `.env` 可修改。
3. 浏览器打开 `http://localhost:8888/`，登录后进「总览看板」即可看到自选行情；
   在「自选股」加一只你关注的 A 股代码。
4. 进「四池配置」给持仓选池——系统会把你自己定的仓位规则变成**交易记账的纪律闸门**。
5. 想让 AI 帮你复盘，先在「系统设置」填入自己的 LLM API Key（或用环境变量），
   再到「分析顾问」提问。配置与账本在本机保存；使用外部模型前请确认发送范围与保密要求。

完整能力见下节；更多截图：[自选股](screenshots/watchlist.png) ·
[四池配置](screenshots/pools.png) · [策略因子库](screenshots/factors.png) ·
[Agent 编排](screenshots/agent.png) · [分析顾问](screenshots/advisor.png) ·
[系统设置](screenshots/settings.png) · [工具箱](screenshots/toolbox.png)。

## 功能特性

- **行情**：按标的与周期选择数据源并降级，适配腾讯、雪球、东方财富、AkShare 及可选星耀数智；实际可用性及时效因来源而异
- **自选股管理**：分组、备注、实时行情表、分时迷你图、个股详情抽屉（K 线 / 指标 / 持仓 / 策略信号）
- **监控与通知**：服务端调度器按交易时段巡检（服务仍在运行时，关闭浏览器不影响调度）；钉钉、飞书、企业微信、邮件多渠道可选（默认全关，按需启用）；信号可经 AI 复核后推送
- **策略与回测**：表达式策略（AST 白名单安全求值）、因子有效性检验（IC/ICIR、分层回测、样本外 walk-forward）、次日开盘撮合回测（含费率/滑点/复利净值）、组合风控（区间位置 / 波动率目标 / 回撤护栏 / 集中度）
- **交易记账**：逐笔记账（买入摊薄成本、卖出回收成交额）、已实现盈亏汇总、绩效复盘（净值曲线 / 最大回撤 / 夏普 / 胜率 / 沪深300 超额）
- **AI Agent**：轻量 ReAct 层，30+ 语义工具转调现有服务，6 个场景（分析顾问 / 信号复核 / 盘后复盘 / 卖出决策 / 策略诊断 / 持仓风险），SSE 流式输出工具调用轨迹；买入/卖出类结论强制先取证再下结论
- **多个本地账号**：按账号划分的自选 / 持仓 / 流水 / 设置 / 策略（SQLite），登录防爆破（全局失败计数 + 指数退避）
- **运维**：数据库每日热备与一键恢复、告警历史、操作审计、数据源熔断告警

## 架构一览

![Stock Sentinel 架构图](docs/images/architecture.zh-CN.svg)

```text
app/
  main.py                    # FastAPI 入口与中间件门禁
  routers/                   # API 路由（stock / company / auth / agent / ...）
  services/                  # 业务服务（行情聚合、回测、记账、监控调度、风控 ...）
  agent/                     # ReAct 运行时、场景提示词、工具注册表
  core/                      # 决策规则单一事实源、表达式安全求值、鉴权
  tools/                     # 可复用 CLI 工具脚本（行情 / 监控 / 自选）
frontend/                    # 单页看板（原生 JS，无构建步骤）
config/                      # *.example.json 模板 + 运行时生成/挂载的配置
docker/                      # Dockerfile 与 compose（本地运行）
tests/                       # unittest 用例（标准库，无额外测试依赖）
```

后端 FastAPI + SQLite；前端原生 JS 单页；应用数据（行情缓存、用户态、告警历史）落在本地 `config/` 与 SQLite，可整目录备份。

## 快速开始

### Windows 免安装绿色版（推荐给普通用户）

到 [Releases](https://github.com/hqh0421/stock-sentinel/releases) 下载
`stock-sentinel-portable-win64-*.zip`，解压后双击 **`start_portable.bat`**：

- 内嵌 Python 运行时，**不需要**安装 Python 或 Docker
- 首次运行自动生成 `.env`（含随机登录口令，可用记事本改）
- 服务就绪后自动打开浏览器 `http://localhost:8888/`；关闭窗口即停止服务
- 全部数据（SQLite、配置、日志）都在解压目录内，搬走目录即完成备份

### Docker（服务器 / 长期运行推荐）

```bash
# 仓库根目录放一份 .env（至少一行 APP_PASSWORD=你的口令），然后：
docker compose -f docker/docker-compose.local.yml up -d --build
```

访问 `http://localhost:8888/`，用 `APP_PASSWORD` 登录。

### 直接运行（Windows + uv）

```bat
start.bat                    # 默认 127.0.0.1:8888，可传参 HOST PORT
```

### 配置

- `cp config/models.example.json config/models.json` 后填入你的 LLM API Key（OpenAI 兼容接口即可，模型名可换）
- 环境变量优先级最高且不会被写回磁盘：
  `MONITOR_STOCK_LLM_API_KEY` / `MONITOR_STOCK_DINGTALK_WEBHOOK_URL` / `MONITOR_STOCK_DINGTALK_SECRET` / `MONITOR_STOCK_XUEQIU_COOKIE` 等，见 `.env.example`
- 用户态数据存 SQLite `config/app.db`，首个注册用户为管理员；推荐用 CLI 建号：

```bash
python -m app.tools.cli.create_user alice
```

### 关于星耀数智（AmazingData）SDK

`app/services/sources/amazingdata_source.py` 是星耀数智官方 SDK 的可选适配器。
该 SDK 为商业授权、不在公共 PyPI，**本仓库不附带其 wheel**。当前 `docker/Dockerfile.local` 不安装私有 SDK；行情链路会自动降级到腾讯 → 雪球 → 东财 → AkShare 兜底（SDK 延迟加载，未安装时不影响其它数据源）。

## 开发与测试

```bash
python -m compileall -q app scripts tests          # 编译检查
for f in tests/test_*.py; do python -m unittest "tests.$(basename "$f" .py)"; done  # 逐模块单测
python scripts/verify_startup.py                   # 完整应用启动冒烟（隔离临时库）
python scripts/harden_secrets.py                   # 密钥泄露只读自检
```

测试在包导入阶段即把数据库路径重定向到临时目录，隔离是框架级的，不依赖人肉约定。
单测按模块逐个跑（而非一次 discover），避开已知的跨模块状态泄漏；CI 也是这么跑的。
贡献指南见 [CONTRIBUTING.md](CONTRIBUTING.md)，安全问题见 [SECURITY.md](SECURITY.md)。

## 安全说明

- `APP_PASSWORD` 用于初始化管理员账号；会话使用 HMAC 签名 Cookie，可通过已登录的账号设置管理口令
- 登录失败计数与指数退避有助于缓解登录滥用，口令校验在线程池执行
- 敏感配置（模型 Key、钉钉 Webhook、雪球 Cookie）建议全部走环境变量；`scripts/harden_secrets.py` 可只读自检仓库中是否有密钥残留
- 默认纯 HTTP，对外暴露请自行加反向代理 + HTTPS，限制访问权限并启用安全会话 Cookie；提供的 Docker Compose 默认在所有宿主机网络接口发布 8888 端口，仅本机使用时应绑定 127.0.0.1 或设置宿主防火墙。
- 交易记账及纪律规则是本地决策支持，不等同于券商端委托拦截或自动下单。交易数据、行情可用性及回测结果存在限制，第三方数据须遵守相应授权与留存条款；AI 结论需人工核验。

## 许可

当前公开项目代码采用 [MIT](LICENSE) 许可证。行情数据、商业 SDK 与模型 API 适用各自的使用条款及访问要求。

## 参与项目

[贡献指南](CONTRIBUTING.md) · [安全政策](SECURITY.md) · [行为准则](CODE_OF_CONDUCT.md)
