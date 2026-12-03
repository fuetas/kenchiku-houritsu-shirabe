#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""e-Gov 法令API v2 から建築関連27法令の全文を取得し、静的JSONを生成する。

使い方:
    python3 scripts/fetch_laws.py            # 全27法令を取得して public/data を再生成
    python3 scripts/fetch_laws.py <lawId>... # 指定した法令だけ再取得（他は既存ファイルを再利用）

生成物:
    public/data/index.json       テーマ・法令メタデータの一覧
    public/data/laws/<lawId>.json 法令ごとの条文全文
    public/data/search.json      全条文のフラットな検索用データ

出典: e-Gov 法令API https://laws.e-gov.go.jp/api/2/law_data/<lawId>
法令リストは scripts/catalog.py（法律しらべ Space の建築関連コーナーのキュレーション）。
"""
import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from catalog import THEMES, ALL_LAWS  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "public" / "data"
LAWS_DIR = DATA_DIR / "laws"
API = "https://laws.e-gov.go.jp/api/2/law_data/{law_id}?response_format=json"


def fetch_json(law_id: str) -> dict:
    req = urllib.request.Request(API.format(law_id=law_id), headers={"User-Agent": "kenchiku-houritsu-shirabe/1.0"})
    with urllib.request.urlopen(req, timeout=120) as res:
        return json.loads(res.read().decode("utf-8"))


def text_of(node) -> str:
    """文字列の子孫を連結する。ルビの読み（Rt）は除外する。"""
    if isinstance(node, str):
        return node
    if not isinstance(node, dict):
        return ""
    if node.get("tag") == "Rt":
        return ""
    return "".join(text_of(c) for c in node.get("children") or [])


def child(node, tag):
    for c in node.get("children") or []:
        if isinstance(c, dict) and c.get("tag") == tag:
            return c
    return None


ITEM_TAGS = {"Item"} | {f"Subitem{i}" for i in range(1, 11)}


def block_lines(node) -> list:
    """Paragraph / Item の中から文の行を順番に取り出す。"""
    lines = []
    for c in node.get("children") or []:
        if not isinstance(c, dict):
            continue
        tag = c.get("tag")
        if tag.endswith("Sentence") and tag != "Sentence":
            t = text_of(c).strip()
            if t:
                lines.append(t)
        elif tag in ITEM_TAGS:
            title_node = None
            for gc in c.get("children") or []:
                if isinstance(gc, dict) and gc.get("tag", "").endswith("Title"):
                    title_node = gc
                    break
            sub = block_lines(c)
            if sub:
                title = text_of(title_node).strip() if title_node is not None else ""
                lines.append((title + "　" if title else "") + sub[0])
                lines.extend(sub[1:])
    return lines


def find_all(node, tag, out=None):
    if out is None:
        out = []
    if isinstance(node, dict):
        if node.get("tag") == tag:
            out.append(node)
        for c in node.get("children") or []:
            find_all(c, tag, out)
    return out


FW = "０１２３４５６７８９"


def fullwidth(n: int) -> str:
    return "".join(FW[int(d)] for d in str(n))


def parse_articles(law_full_text: dict) -> list:
    main = find_all(law_full_text, "MainProvision")
    scope = main[0] if main else law_full_text
    articles = []
    for art in find_all(scope, "Article"):
        if (art.get("attr") or {}).get("Delete") == "true":
            continue
        title_node = child(art, "ArticleTitle")
        caption_node = child(art, "ArticleCaption")
        num_disp = text_of(title_node).strip() if title_node is not None else ""
        caption = text_of(caption_node).strip().strip("（）()") if caption_node is not None else ""
        paras = [c for c in art.get("children") or [] if isinstance(c, dict) and c.get("tag") == "Paragraph"]
        para_texts = []
        for p in paras:
            lines = block_lines(p)
            if lines:
                para_texts.append("\n".join(lines))
        if len(para_texts) > 1:
            para_texts = [f"{fullwidth(i + 1)}　{t}" for i, t in enumerate(para_texts)]
        articles.append(
            {
                "num": (art.get("attr") or {}).get("Num", ""),
                "numDisp": num_disp,
                "caption": caption,
                "text": "\n".join(para_texts),
            }
        )
    return articles


def build_law(entry: dict) -> dict:
    raw = fetch_json(entry["lawId"])
    info = raw.get("law_info") or {}
    rev = raw.get("revision_info") or {}
    articles = parse_articles(raw["law_full_text"])
    return {
        "lawId": entry["lawId"],
        "title": rev.get("law_title") or entry["title"],
        "titleKana": rev.get("law_title_kana") or "",
        "lawNum": info.get("law_num") or "",
        "promulgationDate": info.get("promulgation_date") or "",
        "lawRevisionId": rev.get("law_revision_id") or "",
        "amendmentEnforcementDate": rev.get("amendment_enforcement_date") or "",
        "amendmentLawNum": rev.get("amendment_law_num") or "",
        "amendmentLawTitle": rev.get("amendment_law_title") or "",
        "updated": rev.get("updated") or "",
        "note": entry["note"],
        "articles": articles,
    }


def main() -> None:
    LAWS_DIR.mkdir(parents=True, exist_ok=True)
    only = set(sys.argv[1:])
    laws_by_id = {}
    for entry in ALL_LAWS:
        law_id = entry["lawId"]
        path = LAWS_DIR / f"{law_id}.json"
        if only and law_id not in only and path.exists():
            laws_by_id[law_id] = json.loads(path.read_text(encoding="utf-8"))
            print(f"skip (cached) {law_id}")
            continue
        for attempt in range(3):
            try:
                law = build_law(entry)
                break
            except Exception as e:  # noqa: BLE001
                print(f"retry {law_id}: {e}")
                time.sleep(5)
        else:
            raise SystemExit(f"failed to fetch {law_id}")
        path.write_text(json.dumps(law, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        laws_by_id[law_id] = law
        print(f"fetched {law_id} {law['title']}: {len(law['articles'])} articles")
        time.sleep(1)

    index = {"generatedAt": time.strftime("%Y-%m-%d"), "themes": []}
    search = []
    for theme in THEMES:
        t = {"name": theme["name"], "laws": []}
        for entry in theme["laws"]:
            law = laws_by_id[entry["lawId"]]
            t["laws"].append(
                {
                    "lawId": law["lawId"],
                    "title": law["title"],
                    "titleKana": law["titleKana"],
                    "lawNum": law["lawNum"],
                    "note": law["note"],
                    "promulgationDate": law["promulgationDate"],
                    "amendmentEnforcementDate": law["amendmentEnforcementDate"],
                    "amendmentLawTitle": law["amendmentLawTitle"],
                    "articleCount": len(law["articles"]),
                    "file": f"data/laws/{law['lawId']}.json",
                }
            )
            for a in law["articles"]:
                search.append(
                    {
                        "lawId": law["lawId"],
                        "lawTitle": law["title"],
                        "num": a["num"],
                        "numDisp": a["numDisp"],
                        "caption": a["caption"],
                        "text": a["text"],
                    }
                )
        index["themes"].append(t)

    (DATA_DIR / "index.json").write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (DATA_DIR / "search.json").write_text(json.dumps(search, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"done: {len(laws_by_id)} laws, {len(search)} articles")


if __name__ == "__main__":
    main()
