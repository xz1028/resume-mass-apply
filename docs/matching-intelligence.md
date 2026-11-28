# 匹配工作流与数据分析

本次在既有求职工作台中补充显式工作流、执行分析和评测，不改变推荐页规则评分的含义。AI评分仍作为附加参考；不会因为获得高分而自动触发投递。

## 工作流

单职位评分通过LangGraph执行以下步骤：

```mermaid
flowchart LR
  G[配置检查] --> C[获取JD与检查缓存]
  C --> S[脱敏截断与模型评分]
  S --> V[严格校验]
  V -->|合法| W[保存评分]
  V -->|首次无效| R[重新生成一次]
  R --> V
  V -->|再次无效| F[回退规则评分]
```

配置不可用、缓存命中、输入不足和外部调用失败会提前结束。模型评分仅接受0–100范围内的整数值和非空字符串理由，拒绝布尔值、非有限数字、重复JSON字段及对象类型的理由。兼容JSON代码块与外围说明；不会把100.9截断成100。格式修正最多一次，HTTP客户端的瞬态重试策略仍独立存在。因此llm_calls表示业务层调用次数，不是实际HTTP请求数。

数据库新增ai_match_runs，启动时由既有create_all创建；旧表不改列，不需要清库。记录执行结果、降级分类、缓存状态、业务层模型调用次数、格式修正次数及各阶段耗时。默认保留每用户最近2000条，可由ai_call_log_capacity配置。简历、JD、模型回复与密钥不进入该轨迹表；不启用持久化LangGraph检查点，也不提供重启后从中间节点恢复的承诺。

## 分析入口与SQL

打开工作台“投递记录”页，顶部“AI匹配分析”可选择7/30/90天，查看运行统计、行业评分和最近执行步骤。升级前的缓存评分可进入行业统计，但不会补造历史执行轨迹。

```sh
curl --fail 'http://127.0.0.1:8000/api/v1/ai/matching-analytics?days=30'
```

接口还支持since、until，范围左闭右开；默认30天，days允许1–365。响应包含：

| 字段 | 口径 |
|---|---|
| summary.total_runs | 保留记录中统计期内的执行次数，包含提前降级和缓存命中 |
| summary.success_rate | 返回合法评分的执行数/全部执行数；无样本为null |
| summary.cache_hit_rate | 缓存命中执行数/全部执行数 |
| summary.llm_calls | 业务层模型调用次数，含格式修正；不含客户端内部HTTP重试次数 |
| failures | 按回退原因聚合次数 |
| score_by_industry | 期内每个职位最新缓存评分的行业聚合 |
| recent_runs | 最近20次执行的脱敏阶段记录 |

实现见app/ai/matching/analytics.py：同一响应的查询固定在一个SQLite读快照中，使用参数绑定筛选user_id与时间，GROUP BY统计降级类别，ROW_NUMBER窗口函数对评分和职位元数据去重，再LEFT JOIN计算行业分布。接口仅执行固定只读查询，不执行模型生成的任意SQL。

结果可用率不是准确率，行业均分不是招聘成功率。缓存TTL仅影响读取有效性，不删除行，行业统计也不按TTL排除；LRU会删除缓存。评分与轨迹保留策略不同，两个统计的样本总量可能不同；行业最新评分还可能来自不同历史简历。未增加自由问答式Text-to-SQL，也未宣称节省费用或提升准确率。

## 离线评测与实际模型评测

app/ai/matching/eval_cases.json包含12个虚构样例，覆盖技能匹配、经验差距、专业迁移、格式错误、越界评分和非有限值。人工设计评分区间仅用于诊断；没有真实候选人标签和招聘结果。

默认回放预置响应，不联网、不调用模型：

```sh
python -m app.ai.matching.evaluate --output data/eval-replay.json
```

可传入自行采集的输出，文件格式为case_id到原始模型回复字符串的JSON对象：

```sh
python -m app.ai.matching.evaluate --predictions data/predictions.json --output data/eval-report.json
```

只有显式指定--live才调用模型。认证信息从RMA_EVAL_API_KEY环境变量读取，不通过命令行参数或报告输出。请自行设置变量，不将其写入Git：

```sh
python -m app.ai.matching.evaluate --live --base-url http://127.0.0.1:11434/v1 --model qwen2.5:7b --output data/eval-live.json
```

三种模式输出schema_valid_rate、score_band_agreement及逐案例失败分类。分母均为全部样例，缺失输出算失败。退出码0表示评测过程完成，并不表示所有样例通过。回放中的非法响应是有意保留的边界案例，不能把其结果写成“模型准确率”。--live直接评估原始单轮模型输出，不运行格式修正或匹配缓存；实际工作流行为由单元/集成测试验证，两个结果不能混称。

## 可复用分析Skill

评测文件采用UTF-8保存中文；控制台JSON中的非ASCII字符使用转义，兼容Windows英文代码页及重定向管道，两者解码后内容相同。

[skills/matching-analysis/SKILL.md](../skills/matching-analysis/SKILL.md)提供分析窗口、SQL口径、失败定位和结果验证的指令。可让Codex、Claude Code等支持Skill的工具读取，或按相应工具规则安装。工作台不会自动加载该文件作为模型Prompt；本次没有修改用户的全局Skill配置。

## 验证与能力边界

```sh
python -m pytest -q
```

工作流测试用可控的外部模型替身验证真实LangGraph执行、SQL落库、缓存与有限修正；协议测试通过httpx传输替身验证错误响应处理。它们不是商业模型实测。运行数据保存在本地data目录，默认Git忽略；评测报告建议也放data目录。

未在本轮训练MiniMind、部署vLLM、接入真实车辆数据或验证真实平台投递收益。后续接入自托管模型时可继续使用现有兼容API配置，部署与性能需另外验证。
