# xqclaw2

雪球关注动态采集与总结项目。

当前 MVP 已包含：

- 用 Playwright 复用雪球登录态。
- 捕获关注流 `/v4/statuses/home_timeline.json` 响应。
- 解析帖子、作者、股票和互动计数字段。
- 保存到 SQLite，并按雪球帖子 ID 去重。
- 支持滚动捕获多页关注流。
- 支持 OpenAI-compatible LLM provider/model 切换并保存总结。
- 支持简单定时循环运行。

## Setup

```bash
uv sync
```

如果本机没有 Chrome，或者 Playwright 找不到浏览器，再执行：

```bash
uv run playwright install chromium
```

## Login

先手动登录并保存浏览器状态：

```bash
uv run python tools/xueqiu_probe.py login
```

浏览器打开后，手动登录雪球。确认已经登录后回到终端按 Enter。

## Fetch

抓取关注流并保存到 SQLite：

```bash
uv run xqclaw2 fetch --max-pages 3
```

查看本地数据库统计：

```bash
uv run xqclaw2 stats
```

查看已入库作者：

```bash
uv run xqclaw2 authors
uv run xqclaw2 authors --search 飞
```

默认数据库位置：

```text
.xueqiu/data/xqclaw2.sqlite3
```

## LLM Config

创建本地配置模板：

```bash
uv run xqclaw2 init-config
```

查看可用 provider：

```bash
uv run xqclaw2 providers
```

配置文件位置：

```text
.xueqiu/config.toml
```

API key 通过环境变量或 `.env` 提供，不写入 `config.toml`。支持两个位置：

```text
.env
.xueqiu/.env
```

示例：

```bash
OPENAI_API_KEY="..."
DEEPSEEK_API_KEY="..."
DASHSCOPE_API_KEY="..."
```

`.env` 和 `.xueqiu/` 都已加入 `.gitignore`。

总结最近 24 小时：

```bash
uv run xqclaw2 summarize --since-hours 24
```

切换 provider/model：

```bash
uv run xqclaw2 summarize --provider deepseek --model deepseek-chat
uv run xqclaw2 summarize --provider qwen --model qwen-plus
```

只总结指定作者，作者名使用精确匹配：

```bash
uv run xqclaw2 summarize --since-hours 24 --author 飞翔芸 --provider deepseek
```

多个作者：

```bash
uv run xqclaw2 summarize --since-hours 24 --author 飞翔芸 --author 7X24快讯 --provider deepseek
```

也可以用文件指定作者，每行一个作者名：

```bash
uv run xqclaw2 summarize --since-hours 24 --author-file authors.txt --provider deepseek
```

总结会保存到 SQLite 的 `summaries` 表和 Markdown 文件：

```text
.xueqiu/summaries/
```

## Run Periodically

每 15 分钟抓一次：

```bash
uv run xqclaw2 run --interval-minutes 15 --max-pages 3
```

每次抓取后也生成最近 24 小时总结：

```bash
uv run xqclaw2 run --interval-minutes 15 --max-pages 3 --summarize --summarize-since-hours 24
```

自动总结时也可以限制作者：

```bash
uv run xqclaw2 run --interval-minutes 15 --max-pages 3 --summarize --author 飞翔芸 --provider deepseek
```

测试循环可以限制次数：

```bash
uv run xqclaw2 run --interval-minutes 15 --max-iterations 1
```

## Probe

如果需要重新探测页面实际请求：

```bash
uv run python tools/xueqiu_probe.py discover --headless --wait-ms 12000
```

探测结果会保存到：

```text
.xueqiu/probe_outputs/
```

`.xueqiu/` 里包含登录 Cookie 和私有动态响应，已经加入 `.gitignore`，不要提交。
