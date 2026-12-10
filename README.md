# 热词日报

每天新加坡时间 08:00 自动更新的中文网络热词网页。每个条目包含简明解释、上榜原因、公开热度、在榜历史、来源名称和可核实的原文链接。

## 页面包含什么

- 百度热搜、微博热搜、头条热榜、B 站公开排行榜、小红书推荐流
- 跨来源精确去重与综合排序
- 今日新上榜、持续在榜、再次上榜和排名变化
- 最近 7 日在榜记录与每日历史归档
- AI 辅助解释；模型不可用时自动回退到公开摘要
- 来源级别的超时、重试与失败状态，单个来源异常不会中断整期更新

### 小红书采集

小红书没有无需登录的稳定公开热榜 API，因此使用两种方式：

1. 本机安装了 OpenCLI，并且现有 Chrome 会话能访问小红书时，采集器通过只读推荐流实时刷新。
2. GitHub Actions 没有你的浏览器会话时，使用 `data/xiaohongshu-cache.json` 中最近一次核验的数据，并在网页来源状态中明确显示“缓存数据”和缓存日期。

实时刷新小红书缓存：

```bash
opencli xiaohongshu feed --window background -f json --limit 20
python3 collector.py --no-llm --verbose
```

采集器不会替用户登录，也不会读取浏览器 Cookie。需要更新缓存时，请在已有小红书登录态的 Chrome 会话中手动运行上述命令；其他四个来源仍由 GitHub Actions 每天自动刷新。

## 部署到 GitHub Pages

1. 在 GitHub 创建仓库，将本目录推送到 `main` 分支。
2. 打开仓库的 **Settings → Pages → Build and deployment**，将 **Source** 设为 **GitHub Actions**。
3. 打开 **Actions → Update daily buzzwords → Run workflow**，先手动运行一次。
4. 等 `update` 工作流全部变绿后，在 `deploy` 步骤或仓库 Pages 设置中取得网页地址。

工作流使用：

```text
0 0 * * * UTC  =  08:00 Asia/Singapore
```

新加坡全年不实行夏令时，所以无需随季节改 cron。GitHub 的定时任务可能因平台排队延迟数分钟。

## 解释模型

默认尝试 GitHub Models（`openai/gpt-4o-mini`），使用工作流自带的 `GITHUB_TOKEN`，不需要额外密钥。若仓库或账户没有 Models 权限、调用失败或返回格式不正确，采集器会保留公开摘要并继续发布，不会让整次更新失败。

优先使用 GitHub Models 时，工作流需要以下权限：

```yaml
permissions:
  models: read
```

也可以改用任意 OpenAI 兼容接口：在 **Settings → Secrets and variables → Actions** 中新增：

- `LLM_API_KEY`
- `LLM_BASE_URL`，例如 `https://api.openai.com/v1` 或兼容服务地址
- `LLM_MODEL`

代码不会把密钥写入网页或提交到仓库。若希望始终只用来源摘要，可在工作流中设置 `DISABLE_LLM=1`。

如果 GitHub 用不同的模型名称，可在仓库 **Settings → Secrets and variables → Actions → Variables** 中设置 `LLM_MODEL`，无需修改代码。

## 本地运行

本项目只使用 Python 标准库，不需要安装依赖。

```bash
python3 -m unittest discover -s tests -v
python3 collector.py --no-llm --verbose
python3 -m http.server 8000 --directory site
```

浏览器打开 `http://localhost:8000/`。离线预览页面结构可运行：

```bash
python3 collector.py --demo
```

## 数据与配置

```text
config.json                 来源开关、上限、权重和更新小时
collector.py                采集、合并、解释、归档
site/index.html             静态页面
site/data.json              最新一期
site/history/YYYY-MM-DD.json 每日归档
site/history/index.json     归档目录
data/xiaohongshu-cache.json 小红书最近一次公开数据缓存
```

调整来源数量、权重或停用来源时编辑 `config.json`。公开榜单接口和页面结构可能变化；每次更新前会跑测试，生成的 JSON 也会经过结构校验。所有来源都失败时保留上一版页面，不使用空白数据覆盖。

## 内容边界

页面只保存公开榜单的标题、摘要、排名、热度值和原文链接。热词解释用于导航与理解语境，事实应以原文为准。采集器不会采集用户账户、评论者身份或私人数据。

如果仓库 60 天没有任何提交，GitHub 可能自动暂停公开仓库的定时工作流；重新启用即可。日常自动提交通常会避免这种情况。
