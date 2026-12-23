# -*- coding: utf-8 -*-
"""RareEvo 数据接入层 · 第 1 步：国家罕见病目录（标准层·疾病锚点）

数据来源（均为官方发布，许可：公开政府文件）
  - 第一批罕见病目录（121 种），国卫医发〔2018〕10 号
      https://www.gov.cn/gongbao/content/2018/content_5338244.htm
  - 第二批罕见病目录（86 种），国卫医政发〔2023〕26 号（官方 .doc）
      https://www.gov.cn/zhengce/zhengceku/202309/P020260429440050482485.doc
    官方 .doc 为 OLE2 二进制，正文以 UTF-16LE 存放且与 8 位段混排，直接解码
    会错位；此��先按两种字节对齐各解一次取中文密度更高的一版，仍无法还原表格
    时回退到公开镜像（该镜像逐字转载同一份国卫医政发〔2023〕26 号文件）：
      http://www.hjbjjh.org/list_142/542.html

产出：
  data/raw/catalog_first.html / catalog_second.doc / catalog_second_mirror.html
  data/raw/catalog_first.json / catalog_second.json
  data/processed/rare_disease_catalog.json   合并后的中文罕见病目录（207 种）

用法：  python data/scripts/fetch_catalog.py --out-root data
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import urllib.request

UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "zh-CN,zh;q=0.9",
}

SOURCES = {
    "first": {
        "url": "https://www.gov.cn/gongbao/content/2018/content_5338244.htm",
        "format": "html",
        "filename": "catalog_first.html",
        "batch": "第一批罕见病目录",
        "doc_no": "国卫医发〔2018〕10号",
        "issued": "2018-05-11",
    },
    "second": {
        "url": "https://www.gov.cn/zhengce/zhengceku/202309/P020260429440050482485.doc",
        "format": "doc",
        "filename": "catalog_second.doc",
        "mirror_url": "http://www.hjbjjh.org/list_142/542.html",
        "mirror_filename": "catalog_second_mirror.html",
        "batch": "第二批罕见病目录",
        "doc_no": "国卫医政发〔2023〕26号",
        "issued": "2023-09-18",
    },
}

CJK = re.compile(r"[一-鿿]")


# ---------------------------------------------------------------- 工具

def download(url: str, dest: str, timeout: int = 60) -> str:
    if os.path.exists(dest) and os.path.getsize(dest) > 1000:
        return dest
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
    with open(dest, "wb") as f:
        f.write(data)
    return dest


def strip_tags(s: str) -> str:
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = s.replace(" ", " ").replace("　", " ")
    return re.sub(r"\s+", " ", s).strip()


# ------------------------------------------------- HTML 表格解析（第一批 / 镜像）

def parse_html_table(path: str) -> list:
    """抽取「序号 | 中文名称 | 英文名称」表格行。"""
    raw = open(path, "r", encoding="utf-8", errors="ignore").read()
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", raw, re.S | re.I):
        tds = [strip_tags(td) for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)]
        tds = [t for t in tds if t not in ("", "序号", "中文名称", "中文名", "疾病名称(中文)")]
        if len(tds) < 2:
            continue
        if not tds[0].isdigit():
            continue
        rows.append({"seq": int(tds[0]), "name_zh": tds[1],
                     "name_en": tds[2] if len(tds) > 2 else ""})
    seen, out = set(), []
    for r in rows:
        key = (r["seq"], r["name_zh"])
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


# --------------------------------------------- 第二批：.doc 二进制文本解析

_CELL_RUN = re.compile(
    r"[一-鿿㐀-䶿"
    r"A-Za-z0-9À-ɏ'\-\+\(\)（）／/·、，,：:；;！!？?%\.\s]{2,}"
)


def parse_doc(doc_path: str) -> list:
    """从 Word .doc（OLE2）中抽取表格文本。

    .doc 正文以 UTF-16LE 存放于 WordDocument 流，文件内混排 8 位与 16 位段，
    整体解码会错位。这里对两种字节对齐各解一次，取中文片段更多的一版再按
    「序号 | 中文名 | 英文名」重组。
    """
    data = open(doc_path, "rb").read()
    best: list = []
    for offset in (0, 1):
        try:
            text = data[offset:].decode("utf-16-le", "ignore")
        except Exception:
            continue
        frags = [strip_tags(m.group(0)) for m in _CELL_RUN.finditer(text)]
        frags = [f for f in frags if f and CJK.search(f)]
        if len(frags) > len(best):
            best = frags

    rows = []
    i, n = 0, len(best)
    while i < n:
        f = best[i]
        if re.fullmatch(r"\d{1,3}", f) and i + 1 < n:
            zh = best[i + 1]
            en = best[i + 2] if i + 2 < n else ""
            if zh and not re.fullmatch(r"\d{1,3}", zh) and len(zh) <= 60:
                rows.append({"seq": int(f), "name_zh": zh, "name_en": en})
                i += 3
                continue
        i += 1

    seen, out = set(), []
    for r in rows:
        key = (r["seq"], r["name_zh"])
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


# ---------------------------------------------------------------- 主流程

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-root", default="data")
    args = ap.parse_args()

    root = os.path.abspath(args.out_root)
    raw_dir = os.path.join(root, "raw")
    proc_dir = os.path.join(root, "processed")
    os.makedirs(raw_dir, exist_ok=True)
    os.makedirs(proc_dir, exist_ok=True)

    all_rows = []
    for key, meta in SOURCES.items():
        dest = os.path.join(raw_dir, meta["filename"])
        try:
            download(meta["url"], dest)
        except Exception as e:
            print(f"[{key}] 官方源下载失败: {e}")

        rows = []
        if meta["format"] == "html":
            rows = parse_html_table(dest)
        else:
            rows = parse_doc(dest)
            if len(rows) < 50 and meta.get("mirror_url"):
                mpath = os.path.join(raw_dir, meta["mirror_filename"])
                try:
                    download(meta["mirror_url"], mpath)
                    rows = parse_html_table(mpath)
                    print(f"[{key}] 官方 .doc 解析不足，回退公开镜像 {meta['mirror_url']}")
                except Exception as e:
                    print(f"[{key}] 镜像回退失败: {e}")

        print(f"[{key}] {meta['batch']}: 解析到 {len(rows)} 条")
        for r in rows:
            r["batch"] = meta["batch"]
            r["batch_key"] = key
            r["doc_no"] = meta["doc_no"]
            r["issued"] = meta["issued"]
            r["source_url"] = meta["url"]
            if meta.get("mirror_url"):
                r["mirror_url"] = meta["mirror_url"]
        with open(os.path.join(raw_dir, f"catalog_{key}.json"), "w",
                  encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, indent=1)
        all_rows.extend(rows)

    merged, seen = [], set()
    for r in all_rows:
        k = r["name_zh"].split("/")[0].strip()
        if k in seen:
            continue
        seen.add(k)
        r["catalog_id"] = f"CN-RD-{len(merged)+1:03d}"
        merged.append(r)

    out = os.path.join(proc_dir, "rare_disease_catalog.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({
            "source": "国家卫生健康委员会 第一批/第二批罕见病目录",
            "license": "公开政府文件",
            "counts": {
                "first": sum(1 for r in merged if r["batch_key"] == "first"),
                "second": sum(1 for r in merged if r["batch_key"] == "second"),
                "total": len(merged),
            },
            "diseases": merged,
        }, f, ensure_ascii=False, indent=1)

    print(f"\n合计 {len(merged)} 种罕见病 -> {out}")
    for r in merged[:4]:
        print(f"  {r['catalog_id']} {r['name_zh']}  /  {r['name_en']}")
    if merged:
        print("  ...")
        for r in merged[-3:]:
            print(f"  {r['catalog_id']} {r['name_zh']}  /  {r['name_en']}")


if __name__ == "__main__":
    main()
