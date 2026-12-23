# L2 组合层（Composite Skills）

> 由多个原子 Skill 编排而成，映射四个场景（S1–S4）与通用问答。

## differential_diagnosis（S1 快速鉴别）

    symptom_extraction → entity_linking → kg_query → evidence_lookup
    → conflict_check → confidence_calibrate

输入：现病史 / 检验 / 影像所见
输出：候选罕见病排序 + 每条候选的表型匹配明细、证据强度、缺失的关键表型

## clue_aggregation（S2 沉睡线索挖掘）

    symptom_extraction（多文档）→ entity_linking → evidence_lookup

输入：患者历次就诊病历、检验报告、影像描述
输出：跨时间跨科室的表型聚合结果 + 疑似罕见病提示

## referral_pathway（S3 确诊路径指引）

    kg_query → evidence_lookup → 路径组装

输入：候选疾病
输出：确诊所需检查、推荐科室与转诊路径、随访要点

## evidence_report（S4 决策溯源）

    kg_query（反向引用）→ evidence_lookup → 证据链组装

输入：智能体给出的任一结论
输出：该结论的完整证据链（原文段落 → 指南条款 → 实体关系）

## knowledge_qa（通用）

    kg_query → evidence_lookup
