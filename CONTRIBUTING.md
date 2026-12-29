# Contributing to Stock Sentinel

**English** | [简体中文](#贡献说明)

Thanks for your interest in this project. It is a self-hosted A-share monitoring and
decision-support tool. Please read this before opening an issue or pull request.

> This project is for learning and research only. It is not investment advice.

## Scope: what contributions fit

The product's differentiator is **discipline enforcement** — rules that gate local trade-journal entries and let users review adherence afterward; they do not block brokerage orders.
Contributions that strengthen this core are most welcome:

- Correctness of the trading gate, four-pool allocation, or adherence ledger
- Backtest honesty (no look-ahead, honest limit-up/down handling)
- Data-source resilience and observable degradation
- Tests, CI, and documentation that make the above verifiable

Out of scope: stock-picking signals, "guaranteed return" claims, or anything that
positions the tool as investment advice. See `SECURITY.md` and the positioning
principles in the project docs for the full boundary.

## Development self-check

Use Python 3.11 and install dependencies in an isolated virtual environment: `python -m pip install -r requirements.txt`. Tests use the standard library `unittest`. From the repo root:

```bash
# 1. Compile check
python -m compileall -q app tests scripts

# 2. Frontend syntax (Node 20 (used in CI))
for f in frontend/*.js; do node --check "$f"; done

# 3. Secret-leak self-check (read-only, never prints secret values)
python scripts/harden_secrets.py

# 4. Unit tests — run per module (a full single discover run has a known
#    cross-module state leak in some environments)
for f in tests/test_*.py; do python -m unittest "tests.$(basename "$f" .py)"; done
```

The checked-in `.github/workflows/ci.yml` defines these four checks for push and PR events; verify the actual run status.

**Never point `APP_DB_PATH` at a real database while testing.** `tests/__init__.py`
redirects it to a temp dir at import time and asserts isolation. Any manual
`import app.main` for smoke tests must set `APP_DB_PATH` to a temp path first —
`ensure_initialized()` runs idempotent setup (including session cleanup) even on
the default DB.

## Commit conventions

Use a scoped, imperative subject line:

```
feat(pools): add drift alert threshold config
fix(backtest): count limit-up days as unfilled
docs(prd): record G-series closure evidence
test(discipline): cover fee split by share ratio
```

Scopes follow the module area: `pools`, `backtest`, `discipline`, `agent`, `alert`,
`rules`, `auth`, `ci`, `docs`, `test`, etc. Keep one logical change per commit and
include the test that proves it.

## Pull request process

1. Fork and create a topic branch off `master`.
2. Make the change with a test; run all four self-checks above.
3. Open a PR describing **what changed, why, and how you verified it**. Link any
   related issue.
4. CI must be green. Maintainers review for correctness against the discipline
   invariants (single source of truth, gate wiring, no look-ahead) before merge.

## Contribution rights and scope

Use the public default branch and keep PRs focused on source, tests, shared configuration or documentation. Never submit real API keys, cookies, webhook URLs, personal holdings, private databases or restricted market data. Only contribute material you have the right to submit under the project's [MIT license](LICENSE), and identify third-party material and its applicable terms.

Respect the [Code of Conduct](CODE_OF_CONDUCT.md).

## Reporting bugs

Open an issue with: reproduction steps, expected vs actual behavior, Python/Node
version, OS, and whether you ran from source or the portable package. For
security issues, follow [SECURITY.md](SECURITY.md) instead of a public issue.


---

# 贡献说明

[English](#contributing-to-stock-sentinel) | **简体中文**

Stock Sentinel 是自托管 A 股监控与决策支持工具，仅供学习研究，不构成投资建议。欢迎改进本地交易记账纪律门禁（不拦截券商委托）、四池分配、回测真实性（防止未来信息泄漏）、行情降级可观测性、测试与文档。不要加入保证收益、选股推荐或个性化投资建议。

## 开发自检

Python 3.11，隔离虚拟环境安装 `python -m pip install -r requirements.txt`，前端语法检查使用 Node 20（与 CI 一致）。

```bash
python -m compileall -q app tests scripts
for f in frontend/*.js; do node --check "$f"; done
python scripts/harden_secrets.py
for f in tests/test_*.py; do python -m unittest "tests.$(basename "$f" .py)"; done
```

测试使用标准库 unittest，按模块执行以避免已知跨模块状态泄漏。公开工作流 [CI](.github/workflows/ci.yml) 定义了 master 的 push 和 PR 事件触发的上述检查，请核实实际运行状态。绝不要将 `APP_DB_PATH` 指向真实数据库；手工导入 `app.main` 前先设置独立临时路径。

## 提交与贡献授权

以公开 `master` 分出主题分支，保持变更聚焦，使用清晰的提交主题（例如 `fix(backtest): count limit-up days as unfilled`），PR 说明改动、目的、验证结果和未验证事项，关联相关 Issue。请确保有权依据 [MIT](LICENSE) 贡献相关内容，并说明第三方材料来源及适用条款。

禁止提交真实 API Key、Cookie、Webhook、个人持仓、私有数据库或受限行情。问题反馈附版本、环境、预期/实际行为和合成最小复现；漏洞按[安全政策](SECURITY.md)私密报告。请遵守[行为准则](CODE_OF_CONDUCT.md)。
