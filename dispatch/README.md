# Dispatch 协作协议（Muse ↔ Antigravity）

- Muse 把派单写进 dispatch/ 目录，文件名 dispatch-YYYYMMDD-<slug>.md，含任务、验收标准、截止时间。
- Antigravity 拉取仓库后读最新派单，在 work/<slug>/ 目录下完成工作，代码和结果说明一起提交推送。
- Muse 拉取验收：独立运行测试核对，不照搬结论；通过后负责后续提交，问题写回派单文件。
- 只放通用编程任务；不放个人信息、私密交易内容、公司资料。
- 派单状态写在文件首行：待执行 / 进行中 / 待验收 / 已验收 / 已放弃。
