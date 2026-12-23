# -*- coding: utf-8 -*-
"""HPO 同义词词典加载。"""
from __future__ import annotations

import json
import os
from typing import Dict, List


class SynonymIndex:
    """surface -> [(hpo_id, label, type)] 的倒排索引。"""

    def __init__(self):
        self.index: Dict[str, List[tuple]] = {}

    def add(self, surface: str, hpo_id: str, label: str, ctype: str = "Phenotype") -> None:
        self.index.setdefault(surface, []).append((hpo_id, label, ctype))

    def lookup(self, surface: str) -> List[tuple]:
        return self.index.get(surface, [])

    def __len__(self) -> int:
        return len(self.index)

    @classmethod
    def from_json(cls, path: str) -> "SynonymIndex":
        idx = cls()
        if not os.path.exists(path):
            return idx
        with open(path, "r", encoding="utf-8") as f:
            for item in json.load(f):
                for s in [item.get("label", "")] + list(item.get("synonyms", [])):
                    if s:
                        idx.add(s, item["id"], item.get("label", s), item.get("type", "Phenotype"))
        return idx
