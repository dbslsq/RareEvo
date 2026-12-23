# 服务配置
servers.json 是服务地址清单，端口 8001 图谱、8002 表型、8003 段落。将 mcp-host 改为 Nexent 后端可达的服务名，协议 Streamable HTTP，路径 /mcp。仅在受控网络内提供服务。
1. 在 code/RareEvo 的独立运行副本中按 requirements.txt 准备 Python 环境。按知识库说明放置清单和目录。按 kg_stats.json 的来源将 hp.obo 与 phenotype.hpoa 放入 data/raw。执行 python data/scripts/build_kg.py，再执行 python data/scripts/build_hpo_zh.py。翻译需要通过环境变量配置 DEEPSEEK_API_KEY。确认 artifacts/relations.jsonl、data/processed/synonyms_hpo.json 已生成。
2. 设置 RAREEVO_ROOT 为项目绝对路径，PYTHONPATH 包含项目根和 mcp_services。为两个模型配置本地权重，分别启动 python deploy/rerank_service.py 和 python deploy/embed_service.py。核对 RERANK_BASE_URL 与 EMBED_BASE_URL 分别指向 8602/v1、8601/v1，视部署修改主机名。
3. 在独立进程运行 python -m mcp_services.run_all。首次将生成向量缓存。按 servers.json 在平台注册并扫描，检查 kg_query、kg_reverse_refs、normalize_phenotype、retrieve_clauses。start_mcp.sh 使用原机路径，迁移时按本机路径调整。
4. 独立运行 python deploy/aidp/aidp_rareEvo.py --port 30081。为 Nexent 配置此 AIDP 兼容服务并确认三层库可见。管理部分沿用 Nexent 模拟实现，检索读取项目清单。aidp_search 是平台工具，无需作为第四个 MCP 注册。
5. 在工作台逐项验证。normalize_phenotype 输入脾大，核对 HP:0001744。kg_query 从 Disease、ORPHA:355 出发查一跳 suggests。kg_reverse_refs 传 ev:HPOA:ORPHA:355:HP:0001744。retrieve_clauses 用戈谢病 脾大，检查标准层段落。字段和默认值见 agent/tool_settings.json。数据版本变化时按实际条目重新核对。
