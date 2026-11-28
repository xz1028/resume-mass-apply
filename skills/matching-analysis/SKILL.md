---
name: matching-analysis
description: Use when investigating this project's resume-job matching results, cache behavior, fallback causes, or evaluation reports, especially when high scores or replay results are being interpreted as model accuracy.
---

# 求职匹配分析

用于本仓库运行分析和失败复盘。只读分析不会触发投递；模型配置和真实平台操作不属于本 Skill 的执行范围。

## 获取证据

从项目根目录确认服务地址与分析时间范围；先激活项目虚拟环境，或使用其中的Python（macOS/Linux为.venv/bin/python，Windows为.venv\\Scripts\\python.exe）。不要误用缺少项目依赖的系统Python。读取：

```sh
curl --fail 'http://127.0.0.1:8000/api/v1/ai/matching-analytics?days=30'
python -m app.ai.matching.evaluate
```

服务地址可按实际启动端口替换。不要因为默认端口未响应就另起服务或改用其他数据。若需指定时间，API支持since和until，左闭右开，时区输入会转换为服务所在本地时间。

## 核对业务口径

- 先检查同一响应的内部一致性：successful_runs不能小于cache_hits；failures次数合计必须等于total_runs减successful_runs；recent_runs条数不能超过min(20,total_runs)。若不一致，先查是否混用了用户、时间窗口、不同刷新结果或手工拼接数据；不能用“最近20条”或“缓存策略不同”解释同一运行统计内部的矛盾。
- summary的success_rate是合法评分执行次数/全部执行次数，包含缓存命中；AI关闭、输入不足、模型错误均会计入回退。它不是人工判定的匹配准确率。
- cache_hit_rate与格式修正次数说明运行方式，不能单独证明效果或效率提升。耗时包含缓存和现场调用，比较时必须区分样本构成。
- 行业分布对统计期内每个职位取最新已存评分，SQL窗口函数去重后关联职位元数据；不是每次执行的均分，也不是当前默认简历专属评分。TTL仅影响缓存读取，不删除行，行业统计不按TTL排除；LRU可删除评分。执行轨迹保留上限默认每用户2000条，可由ai_call_log_capacity配置，见响应window.run_retention。两类样本数不要求相等。
- recent_runs只展示最近20条。用failures聚合判断整个保留窗口的分类占比，不能只看最近几条。
- fixture_replay使用预置合成响应；predictions和live_model也只是合成样例与人工设计区间的一致性。score_band_agreement分母为全部样例，包括缺失与格式错误。三种模式均不等于真实招聘质量。

## 定位和验证

按配置不可用、输入不足、外部调用、格式校验、内部执行分别查因。用recent_runs的阶段定位环节：校验不通过可重新生成一次；仍无效则回退，不能通过放宽0–100整数/非空理由校验来提高成功率。

只读诊断阶段到此即可；复现和代码验证阶段可在隔离测试环境运行对应回归测试（测试会创建临时数据库及缓存，不属于严格只读操作）。涉及评分校验与工作流时：

```sh
python -m pytest tests/unit/test_matching_workflow.py tests/integration/test_matching_analytics.py -q
```

只有用户明确要求真实模型评测时才使用evaluate的--live模式；它会向指定服务发送合成评测材料，可能产生调用费用。不得自动读取或输出API密钥、上传用户真实简历。

## 输出

报告应包含分析窗口、样本规模和保留限制；给出已观测数据、可支持的解释、尚缺证据、下一项可验证行动。若要声称优化收益，需相同样本/模型/配置的前后对照，并单列缓存与模型调用；若要评估匹配质量，需额外人工标注和业务指标。
