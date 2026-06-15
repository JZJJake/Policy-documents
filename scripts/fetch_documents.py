#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
每日抓取指定政务网站「前日 + 当日」发布的信息，去重后保存到 documents/ 目录。

为突破政务站点的反爬/WAF（对纯 HTTP 客户端返回 403、或列表为前端 JS 渲染），
本脚本使用真实无头浏览器（Playwright + Chromium）抓取：会执行 JS 人机校验、
渲染动态列表、并携带完整浏览器指纹（zh-CN / Asia/Shanghai / 真实 UA 与请求头）。

可选代理：若站点为地理封锁，设置环境变量 SCRAPER_PROXY（如
http://user:pass@host:port 或 socks5://host:port）即可走国内代理，无需改代码。

- 文件名格式：<发布日期>_<标题>.md （例如 2026-06-15_关于xxx的通知.md）
- 去重依据：documents/_manifest.json 中已记录的详情页 URL
- 运行时区：以北京时间（UTC+8）判断「前日」「当日」
"""

import os
import re
import io
import sys
import json
import datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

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

PROXY = os.environ.get("SCRAPER_PROXY", "").strip()
# 仅做连通性诊断（打印各站点状态码后退出），由工作流 workflow_dispatch 传入
DIAGNOSE = os.environ.get("DIAGNOSE", "").strip() == "1"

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

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
EXTRA_HEADERS = {
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Upgrade-Insecure-Requests": "1",
}

NAV_TIMEOUT = 60000  # ms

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


def fetch_page(page, url):
    """用浏览器打开 url，处理 JS 人机校验，返回 (html, status)。"""
    resp = page.goto(url, wait_until="domcontentloaded", timeout=NAV_TIMEOUT)
    status = resp.status if resp else None
    # 等待网络空闲，让前端列表/校验脚本完成
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:  # noqa: BLE001
        pass
    # 常见 JS 人机校验（加速乐/安全狗等）会先返回中转页并自动刷新，等待后重试一次
    html = page.content()
    if status in (403, 412, 521, 522) or "jsjiami" in html or "redirect" in html.lower()[:2000]:
        try:
            page.wait_for_timeout(4000)
            resp = page.goto(url, wait_until="networkidle", timeout=NAV_TIMEOUT)
            status = resp.status if resp else status
            html = page.content()
        except Exception:  # noqa: BLE001
            pass
    return html, status


def normalize_date(y, m, d):
    return f"{int(y):04d}-{int(m):02d}-{int(d):02d}"


def find_date_near(anchor):
    candidates = [anchor.get("title", "") or "", anchor.get_text(" ", strip=True)]
    parent = anchor
    for _ in range(3):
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
        if len(title) < 4:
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
def run(page):
    os.makedirs(OUT_DIR, exist_ok=True)
    manifest = load_manifest()
    seen = set(manifest.get("seen", []))

    log(f"运行时间(北京): {NOW.isoformat()}")
    log(f"目标日期: {sorted(TARGET_DATES)}")
    log(f"代理: {PROXY or '(无)'}")

    new_count = 0
    for src in SOURCES:
        log(f"\n== {src['name']} ==")
        log(f"   {src['url']}")
        try:
            html, status = fetch_page(page, src["url"])
        except Exception as e:  # noqa: BLE001
            log(f"   [error] 列表页打开失败: {e}")
            continue
        log(f"   HTTP {status}，页面长度 {len(html)}")
        if DIAGNOSE:
            snippet = re.sub(r"\s+", " ",
                             BeautifulSoup(html, "lxml").get_text(" ", strip=True))[:300]
            log(f"   正文片段: {snippet}")
            continue

        items = parse_list(html, src["url"])
        todays = [it for it in items if it["date"] in TARGET_DATES]
        log(f"   解析到条目 {len(items)}，其中前日/当日 {len(todays)}")

        for it in todays:
            if it["url"] in seen:
                continue
            try:
                detail_html, _ = fetch_page(page, it["url"])
                body = extract_content(detail_html)
            except Exception as e:  # noqa: BLE001
                log(f"   [warn] 详情抓取失败: {it['url']} -> {e}")
                body = "(正文抓取失败，仅保留元信息)"

            fpath = os.path.join(OUT_DIR, f"{it['date']}_{sanitize_filename(it['title'])}.md")
            base, ext = os.path.splitext(fpath)
            n = 1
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

    if not DIAGNOSE:
        save_manifest(manifest)
        log(f"\n完成。本次新增文档 {new_count} 篇。")


def main():
    launch_kwargs = {"headless": True,
                     "args": ["--no-sandbox", "--disable-blink-features=AutomationControlled"]}
    if PROXY:
        launch_kwargs["proxy"] = {"server": PROXY}

    with sync_playwright() as p:
        browser = p.chromium.launch(**launch_kwargs)
        context = browser.new_context(
            user_agent=USER_AGENT,
            locale="zh-CN",
            timezone_id="Asia/Shanghai",
            viewport={"width": 1366, "height": 768},
            ignore_https_errors=True,
            extra_http_headers=EXTRA_HEADERS,
        )
        page = context.new_page()
        try:
            run(page)
        finally:
            context.close()
            browser.close()


if __name__ == "__main__":
    sys.exit(main())
