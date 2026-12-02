# BE Handoff · Agent 工具扩展（T-001 ~ T-006）

## 实现说明

- 新增工具：`set_alert_rule`、`add_favorite`、`remove_favorite`、`get_portfolio_performance`、`get_event_risk`、`get_sector_strength`。
- 预警规则扩展：现有 `alert_rules` 增加 `stock_rules` 集合，保存前校验、写入后回读；不改动原全局提醒规则。
- 写工具加入 `_AUTO_WRITE_TOOLS`，理由：用户口述即授权、写后回读复述、错误可一句话改回。
- 事件风险与板块强度为只读服务：akshare 延迟导入、缓存、失败降级，不给买卖建议。
- 提示词补齐十类旧工具调用时机，并加入六个新工具的使用边界。
- 场景白名单已扩展：copilot / sell / daily / risk 按职责获得新工具。

## 契约变更清单

- 无 HTTP API 变更。
- Agent 工具注册表新增 6 个工具名；属于内部 AI 工具契约。
- `alert_rules` 配置新增 `stock_rules` 数组字段，老配置读取时默认空数组，向后兼容。
- 无需前端任务卡：本轮入口仅 Agent 对话。

## 测试结果

- 专项：`python -m unittest tests.test_agent_tools tests.test_event_risk_service tests.test_sector_strength_service tests.test_prompt_tool_usage -v` → 17 passed。
- 全量：`python -m unittest discover -s tests -t .` → 317 passed。
- Lint：改动文件 0 error / 0 warning。

## 已知限制

- P2/P3 外部数据字段以当前 akshare 返回和 mock 夹具为准；真实接口字段变化时会按“不可用”降级。
- 按标的预警规则只做摘要与回读，尚未接入发送层的逐标的通知匹配；本轮验收范围是规则写入与回读。
- 组合绩效回答依赖现有流水/持仓口径；数据不足时明确不可用。
