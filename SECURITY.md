# Security Policy

**English** | [简体中文](#安全政策)

## Reporting a vulnerability

If the repository's GitHub **Security → Report a vulnerability** private reporting feature is available, use it. If it is unavailable, open a public issue only asking for a private reporting channel. Do not include vulnerability details, reproduction steps, affected private systems or credentials in that public issue.

In a private report, include the affected version or commit, impact, expected and actual behavior, and minimal reproduction steps using synthetic data. Do not test third-party or production systems without explicit authorization. Share only the information necessary to reproduce the issue. Please coordinate disclosure privately while the issue is investigated.

## Scope and versions

Reports about authentication and session handling, account isolation, API credentials and cookies, input validation and expression evaluation, local journal and discipline-rule integrity, and data-source handling are welcome. Report the precise affected version or commit; this policy makes no promise of a fixed response time, guaranteed patch release or long-term support window.

## Deployment and secret hygiene

The supplied Compose file publishes the web port; bind it to loopback or restrict it with a firewall for local use. For remote access, use HTTPS and secure cookies. Keep keys in environment variables, never tracked configuration. Run `python scripts/harden_secrets.py` for a read-only secret self-check; rotate compromised credentials at the provider.

This project is for research and decision support, not personalized investment advice or brokerage order execution.

See also [Contributing](CONTRIBUTING.md) and [Code of Conduct](CODE_OF_CONDUCT.md).

---

# 安全政策

[English](#security-policy) | **简体中文**

## 漏洞报告

如果仓库的 GitHub **Security → Report a vulnerability** 私密漏洞报告功能可用，请通过该功能报告。如果尚未启用，可提交公开 Issue **仅询问私密联系渠道**，不得在公开 Issue 中附带漏洞详情、复现步骤、受影响的私有系统或凭据。

私密报告请说明受影响版本或提交、影响、预期与实际行为，以及使用合成数据的最小复现步骤。未经明确授权不得测试第三方或生产系统，只分享复现所需的最少信息。调查过程中请协调私密披露。

## 范围与版本

欢迎报告身份认证与会话管理、账号隔离、API 凭据与 Cookie、输入校验和表达式求值、本地记账与纪律规则完整性、数据源处理方面的安全问题。请标明准确受影响版本或提交；本政策不承诺固定响应时限、补丁发布时间或长期支持周期。

## 部署与凭据安全

提供的 Compose 文件会发布 Web 端口；仅本机使用时绑定回环地址或使用防火墙限制访问。远程访问使用 HTTPS 与安全 Cookie。密钥使用环境变量而非被跟踪的配置文件；可运行 `python scripts/harden_secrets.py` 进行只读密钥自检，并在供应商侧轮换已泄露凭据。

本项目用于研究与决策支持，不提供个性化投资建议或券商交易委托执行。

另见[贡献指南](CONTRIBUTING.md)和[行为准则](CODE_OF_CONDUCT.md)。
