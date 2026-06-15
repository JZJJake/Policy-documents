#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
每日抓取指定政务网站「前日 + 当日」发布的信息，去重后保存到 documents/ 目录。

- 文件名格式：<发布日期>_<标题>.md  （例如 2026-06-15_关于xxx的通知.md）
- 去重依据：documents/_manifest.json 中已记录的详情页 URL
- 运行时区：以北京时间（Asia/Shanghai, UTC+8）判断「前日」「当日」

说明：目标站点为四川省 / 绵阳市政务网站，部分为 JS 渲染的列表页。
脚本对列表页采用「锚点 + 邻近日期」的通用解析方式，首次真实运行后可能需要
针对个别站点微调选择器（见 SOURCES 与 parse_list）。
"""

import os
import re
import io
import sys
import json
import time
import datetime
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------
BEIJING = datetime.timezone(datetime.timedelta(hours=8))
NOW = datetime.datetime.now(BEIJING)
TODAY = NOW.date()
YESTERDAY = TODAY - datetime.timedelta(days=1)
TARGET_DATES = {TODAY.isoformat(), YESTERDAY.isoformat()}

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "documents")
MANIFEST_PATH = os.path.join(OUT_DIR, "_manifest.json")

# 待抓取的列表页。name 仅用于日志与文档归属标注。
SOURCES = [
    {"name": "四川省发展和改革委员会-新闻公告",
     "url": "https://fgw.sc.gov.cn/sfgw/xwgwy/common_list.shtml"},
    {"name": "四川省人民政府-在线访谈",
     "url": "https://www.sc.gov.cn/10462/c110462/list_ft.shtml"},
    {"name": "四川省发展和改革委员会-发改要闻",
     "url": "https://fgw.sc.gov.cn/sfgw/fgyw/common_list.shtml"},
    {"name": "四川省经济和信息化厅-文件发布",
     "url": "https://jxt.sc.gov.cn/scjxt/wjfb/common_list.shtml"},
    {"name": "绵阳市政务服务中心-新闻",
     "url": "https://zwzx.cngy.gov.cn/news/list/20180521123417949.html"},
    {"name": "绵阳市人民政府-行政规范性文件",
     "url": "https://www.cngy.gov.cn/zcwjk.html?ty=xzxgfwj"},
]

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"),
    "Accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,"
               "image/avif,image/webp,*/*;q=0.8"),
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

# 匹配 2026-06-15 / 2026/06/15 / 2026.06.15 / 2026年6月15日
DATE_RE = re.compile(r"(20\d{2})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})")

# 详情页正文常见容器，按优先级尝试
CONTENT_SELECTORS = [
    "#zoom", ".TRS_Editor", ".article-content", ".article_content",
    ".content", ".view", ".detail", ".text", "#content", ".article", "#article",
]


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------
def log(msg):
    print(msg, flush=True)


def http_get(url, timeout=30):
    """带重试与编码探测的 GET。SSL 失败时回退到不校验证书。"""
    last_err = None
    for attempt, verify in ((1, True), (2, True), (3, False)):
        try:
            r = requests.get(url, headers=HEADERS, timeout=timeout, verify=verify)
            r.raise_for_status()
            # 政务站点多为 GBK/GB2312，requests 有时探测不准
            if not r.encoding or r.encoding.lower() in ("iso-8859-1",):
                r.encoding = r.apparent_encoding or "utf-8"
            return r.text
        except Exception as e:  # noqa: BLE001
            last_err = e
            log(f"    [warn] GET 失败 (尝试{attempt}, verify={verify}): {e}")
            time.sleep(2 * attempt)
    raise last_err


def normalize_date(y, m, d):
    return f"{int(y):04d}-{int(m):02d}-{int(d):02d}"


def find_date_near(anchor):
    """在锚点自身、title 属性及邻近父节点文本中查找日期。"""
    candidates = [anchor.get("title", "") or "", anchor.get_text(" ", strip=True)]
    parent = anchor
    for _ in range(3):  # 向上找几层，覆盖 li/tr/div 包裹
        parent = parent.parent
        if parent is None:
            break
        candidates.append(parent.get_text(" ", strip=True))
    for text in candidates:
        m = DATE_RE.search(text)
        if m:
            return normalize_date(*m.groups())
    return None


def parse_list(html, base_url):
    """通用列表解析：收集 (标题, 详情URL, 发布日期)。"""
    soup = BeautifulSoup(html, "lxml")
    seen = set()
    items = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if (not href or href.startswith("#")
                or href.lower().startswith("javascript")
                or href.lower().startswith("mailto:")):
            continue
        title = a.get_text(strip=True) or (a.get("title", "") or "").strip()
        if len(title) < 4:  # 跳过「更多」「首页」等导航
            continue
        date = find_date_near(a)
        if not date:
            continue
        full = urljoin(base_url, href)
        if full in seen:
            continue
        seen.add(full)
        items.append({"title": title, "url": full, "date": date})
    return items


def extract_content(html):
    """从详情页提取正文纯文本。"""
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    for sel in CONTENT_SELECTORS:
        node = soup.select_one(sel)
        if node and len(node.get_text(strip=True)) > 50:
            return node.get_text("\n", strip=True)
    body = soup.body or soup
    return body.get_text("\n", strip=True)


def sanitize_filename(name, max_len=80):
    name = re.sub(r"[\\/:*?\"<>|\r\n\t]", "", name)
    name = re.sub(r"\s+", " ", name).strip()
    return name[:max_len] if len(name) > max_len else name


def load_manifest():
    if os.path.exists(MANIFEST_PATH):
        try:
            with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:  # noqa: BLE001
            log("  [warn] manifest 解析失败，将重建")
    return {"seen": []}


def save_manifest(manifest):
    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    manifest = load_manifest()
    seen = set(manifest.get("seen", []))

    log(f"运行时间(北京): {NOW.isoformat()}")
    log(f"目标日期: {sorted(TARGET_DATES)}")

    new_count = 0
    for src in SOURCES:
        log(f"\n== {src['name']} ==")
        log(f"   {src['url']}")
        try:
            html = http_get(src["url"])
        except Exception as e:  # noqa: BLE001
            log(f"   [error] 列表页抓取失败，跳过: {e}")
            continue

        items = parse_list(html, src["url"])
        todays = [it for it in items if it["date"] in TARGET_DATES]
        log(f"   解析到条目 {len(items)}，其中前日/当日 {len(todays)}")

        for it in todays:
            if it["url"] in seen:
                continue
            try:
                detail_html = http_get(it["url"])
                body = extract_content(detail_html)
            except Exception as e:  # noqa: BLE001
                log(f"   [warn] 详情抓取失败: {it['url']} -> {e}")
                body = "(正文抓取失败，仅保留元信息)"

            fname = f"{it['date']}_{sanitize_filename(it['title'])}.md"
            fpath = os.path.join(OUT_DIR, fname)
            # 极少数同名冲突时追加序号
            n = 1
            base, ext = os.path.splitext(fpath)
            while os.path.exists(fpath):
                n += 1
                fpath = f"{base}_{n}{ext}"

            with io.open(fpath, "w", encoding="utf-8") as f:
                f.write(f"# {it['title']}\n\n")
                f.write(f"- 来源栏目：{src['name']}\n")
                f.write(f"- 发布日期：{it['date']}\n")
                f.write(f"- 原文链接：{it['url']}\n")
                f.write(f"- 抓取时间：{NOW.isoformat()}\n\n")
                f.write("---\n\n")
                f.write(body + "\n")

            seen.add(it["url"])
            manifest.setdefault("seen", []).append(it["url"])
            new_count += 1
            log(f"   [+] 已保存: {os.path.basename(fpath)}")

    save_manifest(manifest)
    log(f"\n完成。本次新增文档 {new_count} 篇。")


if __name__ == "__main__":
    sys.exit(main())
