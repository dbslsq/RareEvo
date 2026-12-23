# 三层知识库
标准层 standard 207 篇含目录出处，其中 195 篇匹配到疾病。业务层 business 195 篇为合成情景。literature 773 篇为题名、PMID 和 PubMed 链接卡，受分发条件限制未附原始摘要。原库 15792 段，交付版文献卡分段有变化，不可据此声称完整复现线上检索。
manifest.json 按 doc_id 索引交付内容，paragraphs 保留段落次序。sources.json 记录原文件与交付件 MD5、相对路径及原段落数。kg_stats.json 提供图谱统计和原始来源，rare_disease_catalog.json 为两批目录。表型来源 Human Phenotype Ontology，https://hpo.jax.org/ ，衍生的中文映射和合成文本由项目整理。使用和再分发须遵守 HPO、目录及原论文各自条款。
在新的项目副本中将本目录的 manifest.json 和三个层目录放在 data/processed/kb 下，将 rare_disease_catalog.json 放入 data/processed。用独立的空缓存目录启动检索。要恢复原文，按 PMID 从合法来源取得摘要，使用 data/scripts/fetch_pubmed.py 对应的记录格式准备 data/raw/pubmed_rare_disease.json。构图和中文词表就绪后运行 python data/scripts/build_kb.py。按 sources.json 检查文献 ID、段落数和 MD5。上游变化可能导致不一致。索引需随清单重新构建。
