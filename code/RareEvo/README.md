# RareEvo 复现说明

服务器 /root/RareEvo 维护源码。部署采用 Python 3.10、MCP SDK v1、DeepSeek Chat、BAAI/bge-small-zh-v1.5（512 维）和 BAAI/bge-reranker-base。deploy/aidp 为自建 AIDP 兼容服务和管理接口参考实现。模型与部署端点应按实际网络配置，包内不含密钥、原始语料、完整图谱和向量缓存。

## 评测

在本目录执行。已有离线输出可以直接复核。

    python3 eval/test_scoring.py
    python3 eval/eval_retrieval.py --input reports/retrieval_predictions.jsonl
    python3 eval/eval_e2e.py --input reports/e2e_baseline.jsonl --output reports/l3_baseline.json

在具备原始数据和运行环境的服务器上，从源数据重建并核验如下。

    python3 eval/build_eval_sets.py
    bash eval/run_all.sh
    python3 eval/validate_sets.py --full

重新调用 MCP 需要 8002 和 8003 服务在线。先将 reports 下两份以工具名命名的 JSONL 日志另存，避免复用相同数据集的缓存，再执行 PYTHON=/opt/embed-venv/bin/python bash eval/run_all.sh --collect。评分程序只接受显式的预测记录。模型错误或缺失预测不能计作零分。

- gold.jsonl 从 2026-12-09 的 phenotype.hpoa 原始记录按疾病抽样，种子 42。限定 P 类，剔除否定和排除频率，按疾病与 HPO 去重。只在抽中疾病内比较 src/dst 预测，按置信度降序截取前 K 条。该检验反映数据导入一致性，不能代表盲测、迁移增益或主动学习效果。
- retrieval_eval.jsonl 每题保留一个中文表型及疾病限定查询。归一化使用明确给定的表型短语，证据检索使用完整问句。按文档与从零开始的段落编号精确匹配前五条。标注来自标准层，检索池包含全部三层。
- e2e_eval.jsonl 从业务情景提取 3 至 5 个表型，去掉病名、编码和来源，保留答案作为独立字段。与检索题的疾病集合互斥。standard_baseline.py 仅使用 query 及标准层文字，按罕见程度加权匹配，不访问业务库。耗时只含索引建好后的本地查询。减少症状对照按题中固定次序取前 K 项。结果只代表合成同源回归，不是 Nexent 线上智能体或临床性能。

## 数据和服务

原始完整 hp.obo、phenotype.hpoa 放在 data/raw。运行 data/scripts 下的 fetch_catalog.py、fetch_pubmed.py、build_kg.py、build_hpo_zh.py、build_kb.py 生成语料及索引输入。翻译步骤涉及外部模型调用。使用数据前核对来源许可及版本。不要用 ontology/pipeline.py 原型覆盖已构建图谱。

部署时先准备依赖和模型，再单独启动 deploy/embed_service.py、deploy/rerank_service.py。执行 python -m mcp_services.run_all 启动工具，按平台环境配置 deploy/aidp/aidp_rareEvo.py。可选 Docker Compose 已验证配置语法，未进行镜像实机部署测试。Nexent 容器访问宿主机服务需要使用容器可达地址。不要将管理端口直接开放到公网。

## 工作台与检索复测

当前版本通过本租户模型运行，五个工具名和发布版提示词见 reports/agent-version.json。reports/workbench.json 保存三轮工作台用户输入、最后一条对外回答、工具名、知识库显示名和耗时。第二轮在 AIDP 改动之前，第三轮在改动之后。两轮均由工具按可访问知识库范围检索。工作台独立的向量记忆不可用，本轮未验证跨会话记忆。

证据检索先在标准目录元数据中匹配疾病标题或标识与表型词或 HPO 编号，将同时匹配的原文行优先排列，再补充语义结果。AIDP 保留原知识库、元数据、阈值与通道过滤。排序分值不代表诊断概率。题面直接给出疾病和标准表型，本轮衡量已知关联定位，不能说明新病种、口语表型或临床泛化能力。

- reports/before 保存修改前的 MCP 运行记录。修改后重新请求两项 MCP 工具各 120 次。AIDP 单独通过 FusionSearch 发送同样的 120 题，开启重排并取前五。未对旧版 AIDP 运行完整基线。
- 运行 python3 eval/compare_retrieval.py 复算 reports/comparison.json 及 paired_ranks.csv。排名从 1 开始，0 表示前五未命中。表型归一化排名与证据定位排名是不同指标。
- 如需重新调用本机 AIDP，请配置 AIDP_API_KEY 和 RAREEVO_KDS_IDS（逗号分隔的当前三库编号），使用 python3 eval/collect_aidp.py。各工具日志与当前部署相关，再采集前先归档。运行 python3 -m unittest discover -s eval 检查评分与检索。
