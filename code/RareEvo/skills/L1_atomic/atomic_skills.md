# L1 原子层（Atomic Skills）

> 单一职责、可组合。定义按需加载，只在调用时才进入上下文。

## symptom_extraction

- **输入**：病历 / 主诉文本
- **输出**：结构化表型候选集
- **依赖工具**：`phenotype_normalizer`
- **约束**：必须保留否定与程度修饰；「无发热」输出为 polarity=negative，不得进入阳性表型集。

## entity_linking

- **输入**：表型候选
- **输出**：HPO 标准概念集（hpo_id + 置信度）
- **依赖工具**：`phenotype_normalizer`
- **约束**：优先上位概念归并；候选置信度低于阈值时输出 `unmapped` 而非强行链接。

## kg_query

- **输入**：实体 ID + 关系白名单
- **输出**：子图 + 关系置信度 + 证据锚点
- **依赖工具**：`rare_disease_kg`
- **约束**：必须传 `relation_types` 白名单；`with_provenance=true`；`min_confidence` 不低于 0.3。

## evidence_lookup

- **输入**：实体 / 关系
- **输出**：原文证据（段落 + 文档标题 / 章节路径 / 段落序号 / 字符偏移）
- **依赖工具**：`guideline_retriever`
- **约束**：`require_locator=true`，无法定位的结果视为无效。

## conflict_check

- **输入**：多源证据
- **输出**：冲突清单
- **依赖工具**：`rare_disease_kg`、`guideline_retriever`
- **约束**：互斥关系（如某药可用/禁用、某表型阳性/阴性）必须显式列出，不得静默择一。

## confidence_calibrate

- **输入**：候选排序分数
- **输出**：校准后概率
- **依赖工具**：无（本地 Isotonic 校准）
- **约束**：必须输出校准后的概率而非原始分数；下游阈值判定基于概率。
