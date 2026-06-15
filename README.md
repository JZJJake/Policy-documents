# Policy-documents

自动抓取四川省 / 绵阳市相关政务网站「前日 + 当日」发布的信息，按 `日期_标题.md`
保存到 [`documents/`](documents/) 目录，并对已抓取内容去重。

## 运行机制

- 调度：GitHub Actions 定时任务，**北京时间每天 07:00**（cron `0 23 * * *`，UTC）。
- 脚本：[`scripts/fetch_documents.py`](scripts/fetch_documents.py)
- 工作流：[`.github/workflows/daily-fetch.yml`](.github/workflows/daily-fetch.yml)
- 去重：[`documents/_manifest.json`](documents/_manifest.json) 记录已抓取详情页 URL。
- 时区：以北京时间（UTC+8）判断「前日」「当日」。

## 抓取来源

| 栏目 | 列表页 |
| --- | --- |
| 四川省发改委-新闻公告 | https://fgw.sc.gov.cn/sfgw/xwgwy/common_list.shtml |
| 四川省人民政府-在线访谈 | https://www.sc.gov.cn/10462/c110462/list_ft.shtml |
| 四川省发改委-发改要闻 | https://fgw.sc.gov.cn/sfgw/fgyw/common_list.shtml |
| 四川省经信厅-文件发布 | https://jxt.sc.gov.cn/scjxt/wjfb/common_list.shtml |
| 绵阳市政务服务中心-新闻 | https://zwzx.cngy.gov.cn/news/list/20180521123417949.html |
| 绵阳市人民政府-行政规范性文件 | https://www.cngy.gov.cn/zcwjk.html?ty=xzxgfwj |

## 手动运行

仓库页面 → **Actions** → **每日抓取政策文件** → **Run workflow**，
或本地：

```bash
pip install -r requirements.txt
python scripts/fetch_documents.py
```

## 反屏蔽方案

政务站点对纯 HTTP 客户端（curl / requests）常返回 `403`，多为应用层 WAF / JS 人机校验
（加速乐、安全狗等）或前端 JS 渲染所致。本项目采用**真实无头浏览器（Playwright +
Chromium）**抓取以突破：

1. 执行 JS 人机校验、渲染动态列表；
2. 携带完整浏览器指纹（`zh-CN` / `Asia/Shanghai` / 真实 UA 与请求头）。

**若仍为地理封锁**（仅允许中国大陆 IP）：在仓库 **Settings → Secrets and variables →
Actions** 添加 secret `SCRAPER_PROXY`（如 `http://user:pass@host:port` 或
`socks5://host:port`，需国内可访问的代理），脚本会自动经其访问，无需改代码。仍不通时，
可改用部署在中国大陆的**自托管运行器（self-hosted runner）**。

### 连通性诊断

首次接入时建议先跑诊断，确认每个站点的真实状态码（不抓取、不提交）：
Actions → **每日抓取政策文件** → **Run workflow** → `diagnose` 填 `1`。
日志会打印各站点 `HTTP <状态码>`，据此判断是 WAF 已绕过、还是需要加代理。

## 说明与注意事项

- **定时任务仅在默认分支生效**：`schedule` 触发的工作流只会在仓库默认分支上运行。
  当前改动位于开发分支，需合并/设为默认分支后定时任务才会自动执行；之前可用
  `workflow_dispatch` 手动测试。
- **列表解析为通用方案**：脚本采用「锚点 + 邻近日期」的方式解析列表页；若某站点结构特殊，
  首次成功访问后可针对该站点微调 `scripts/fetch_documents.py`
  （`SOURCES` / `parse_list` / `CONTENT_SELECTORS`）。
