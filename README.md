# RareEvo —— 罕见病多源证据推理与决策溯源智能体

> 第十一届华为 ICT 大赛 · 创新赛 · 赛题 3：基于华为 ModelEngine Nexent 打造可进化决策智能体

RareEvo 面向中文罕见病证据核对场景，基于华为 ModelEngine Nexent 平台构建：把**中文表型归一化**、**疾病—表型知识图谱正反向查询**与**段落级证据检索**三条通路整合进同一个智能体，使每一条结论都携带可回查的证据锚点（`ev:HPOA:…` / `doc_id#pN`）。

## 核心特性

- **三路表型归一化**：词典（0.55）、向量（0.25）、LLM 闭集判别（0.20）三路归一化加权融合；支持否定与程度切分（8 字符窗口，11 种否定模式 / 7 种程度模式）。
- **受约束多跳图谱遍历**：关系白名单 + 置信度剪枝 + 跳数上限三重约束，覆盖 207 种国家目录病种、12,884 个疾病节点、271,340 条疾病—表型边（平均置信度 0.6344）。
- **锚点优先的条款级检索**：标准层（207 篇）/ 文献层（773 篇）/ 业务层（195 篇）三层语料共 1,175 篇、15,792 个段落；排序按别名词长降序 → 表型字段匹配长度降序 → 文档 ID → 段落序号。
- **三个自研 MCP 服务 / 四个工具**：`kg_query`、`kg_reverse_refs`、`normalize_phenotype`、`retrieve_clauses`，全部注册到 Nexent 并实测可用。
- **可观测量化的效果**：在 120 条固定评测集上，检索通道首位命中由 2/120 提升至 120/120，覆盖率由 16.67% 提升至 100%，MRR@5 由 0.06417 提升至 1.00000。

## 评测结果（120 条固定评测集）

| 通道 | top-1 命中 | top-5 命中 | MRR@5 | 中位耗时 (ms) |
| --- | --- | --- | --- | --- |
| MCP 检索（优化前） | 2 / 120 | 20 / 120 | 0.06417 | 2424.2 |
| MCP 检索（优化后） | 120 / 120 | 120 / 120 | 1.00000 | 2404.4 |
| 平台知识库路径 | 120 / 120 | 120 / 120 | 1.00000 | 504.0 |

> 口径说明：评测集为已知疾病与标准表型的关联定位查询，衡量的是检索与证据定位能力，不代表真实病例诊断准确率；合成临床情景不能作为医学依据。

## 仓库结构

```
.
├── LICENSE                 MIT
├── README.md               本文件
├── agent/                  Nexent 智能体配置摘要（rareevo_agent.json，不含密钥）
├── code/RareEvo/           全部源码、评测与复现说明（见该目录 README.md）
│   ├── mcp_services/       三个自研 MCP 服务（表型归一化 / 图谱查询 / 证据检索）
│   ├── data/               语料与图谱构建脚本、评测集
│   ├── eval/               三层评测代码（本体级 / 检索级 / 端到端）
│   ├── config/             工作流模板与模型端点声明（脱敏）
│   ├── ontology/           本体半自动构建原型
│   ├── prompts/            检索规划与证据核验提示词
│   ├── skills/             L0/L1/L2 分层 Skill 定义
│   ├── deploy/             部署脚本、自托管向量/重排服务、AIDP 兼容知识服务
│   └── reports/            评测输出与工作台实测记录
├── docs/                   架构图与调试迭代记录
├── knowledge_base/         三层语料范围说明（语料正文不随仓库分发）
├── mcp/                    MCP 服务注册说明
└── screenshots/            截图要求说明
```

## 快速开始

完整复现步骤见 [`code/RareEvo/README.md`](code/RareEvo/README.md)。最短路径：

```bash
cd code/RareEvo
pip install -r requirements.txt

# 离线复核已有评测结果
python3 eval/test_scoring.py
python3 eval/eval_retrieval.py --input reports/retrieval_predictions.jsonl

# 启动三个自研 MCP 服务（需先配置 DEEPSEEK_API_KEY 等环境变量）
python3 -m mcp_services.run_all
```

Nexent 平台部署与知识库构建见 `code/RareEvo/deploy/` 与 `code/RareEvo/README.md`；部署脚本中的路径（如 `/root/RareEvo`）请按实际环境调整。

## 数据来源与许可

- **HPO / HPOA**（Human Phenotype Ontology）：使用 HPO 术语与疾病—表型注释，遵循其许可（署名、标注版本、不改动内容与逻辑关系）。HPO 官网 <https://hpo.jax.org/>。
- **《第一批罕见病目录》《第二批罕见病目录》**：国家卫生健康委等发布（国卫医发〔2018〕10 号、国卫医政发〔2023〕26 号），标准层语料以此为基础整理。
- **PubMed**：文献层语料由 PubMed 摘要构建，保留 PMID/DOI/MeSH 标注。
- **Nexent**：华为 ModelEngine 开源智能体平台（MIT），本项目在其上做二次开发（MCP 服务、知识库服务与评测）。
- 仓库**不包含**原始语料正文、完整图谱与向量缓存；如需重建请使用 `code/RareEvo/data/scripts/` 下的脚本并自行核对来源许可。

## 许可

本项目采用 [MIT License](LICENSE)。

## 免责声明

本项目仅用于研究与竞赛演示，不构成医疗建议、诊断或处方依据。业务层数据为合成的临床情景，不是真实病历。
