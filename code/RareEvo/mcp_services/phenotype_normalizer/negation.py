# -*- coding: utf-8 -*-
"""否定与程度修饰识别。

这是 1.4.1 记录的第 (3) 类问题的根治位置：早期版本把「无发热、无咳嗽」
抽成阳性表型并直接进入图谱，导致候选病种被错误抬升。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Tuple

NEGATION_PATTERNS = [
    r"无", r"未", r"没有", r"不伴", r"未见", r"未诉", r"否认", r"排除",
    r"不伴及", r"无明显", r"未出现", r"不出现",
]
DEGREE_PATTERNS = [r"轻度", r"中度", r"重度", r"明显", r"轻微", r"显著", r"剧烈"]
NEG_WINDOW = 8          # 否定词向前影响窗口（字符数）


@dataclass
class Segment:
    text: str
    polarity: str      # positive / negative / degree
    degree: str = ""


def split_negation_and_degree(text: str) -> Tuple[List[Segment], List[str]]:
    """把原文切成带极性标注的片段。

    Returns:
        (segments, negations) —— 片段列表 + 原文中的否定词列表
    """
    marks: List[Tuple[int, str, str]] = []
    for pat in NEGATION_PATTERNS:
        for m in re.finditer(pat, text):
            marks.append((m.start(), "negative", m.group(0)))
    for pat in DEGREE_PATTERNS:
        for m in re.finditer(pat, text):
            marks.append((m.start(), "degree", m.group(0)))
    marks.sort()

    segments: List[Segment] = []
    negations: List[str] = []
    prev_end = 0
    for start, kind, word in marks:
        if kind == "negative":
            negations.append(word)
        # 否定词之后的 NEG_WINDOW 个字符内为受影响区间
        end = min(len(text), start + len(word) + NEG_WINDOW)
        if start > prev_end:
            segments.append(Segment(text[prev_end:start], "positive"))
        segments.append(Segment(text[start:end], kind, word))
        prev_end = end
    if prev_end < len(text):
        segments.append(Segment(text[prev_end:], "positive"))

    # 合并相邻同极性片段
    merged: List[Segment] = []
    for s in segments:
        if merged and merged[-1].polarity == s.polarity and merged[-1].degree == s.degree:
            merged[-1].text += s.text
        else:
            merged.append(s)
    return merged, negations
