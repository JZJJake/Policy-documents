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

## 说明与注意事项

- **定时任务仅在默认分支生效**：`schedule` 触发的工作流只会在仓库默认分支上运行。
  当前改动位于开发分支，需合并到默认分支后定时任务才会自动执行；合并前可用
  `workflow_dispatch` 手动测试。
- **目标站点可能屏蔽数据中心 IP**：这些政务站点对部分非中国大陆 / 数据中心 IP 返回
  `403`。GitHub Actions 运行器（美国）能否访问需以首次真实运行结果为准；如被屏蔽，
  需改用可访问的代理或自托管运行器（self-hosted runner）。
- **列表解析为通用方案**：脚本采用「锚点 + 邻近日期」的方式解析列表页，对服务端渲染的
  页面有效；若某站点为纯前端 JS 渲染或结构特殊，首次运行后需针对该站点微调
  `scripts/fetch_documents.py`（`SOURCES` / `parse_list` / `CONTENT_SELECTORS`）。
