# 🪨 矿权日报 Agent — 运行指南

## 环境要求

- Python 3.11+
- Docker & Docker Compose（推荐）
- 或本地 Python 虚拟环境

---

## 方式一：Docker Compose 一键启动（推荐）

```bash
# 在项目根目录下
docker-compose up -d

# 等待 3 个 MCP Server 启动（约 10 秒）
# 健康检查会自动验证各端口

# 运行 Agent
docker-compose exec mining-news-mcp python agent.py
```

---

## 方式二：本地 Python 运行

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 启动 3 个 MCP Server（开 3 个终端窗口）

```bash
# 终端 1 — 新闻 Server (8001)
python servers/news_server.py

# 终端 2 — PDF Server (8002)
python servers/pdf_server.py

# 终端 3 — 价格 Server (8003)
python servers/price_server.py
```

### 3. 运行 Agent

```bash
# 默认查询（Pilbara 锂矿简报）
python agent.py

# 自定义查询
python agent.py "copper Chile mining output"

# 交互模式
python agent.py --interactive
```

---

## 单独测试每个 MCP 工具

### 测试新闻 Server (8001)

```python
import httpx, json

# search
r = httpx.post("http://localhost:8001/messages", json={
    "jsonrpc": "2.0", "id": 1, "method": "tools/call",
    "params": {"name": "search", "arguments": {"query": "lithium", "days": 7}}
}, headers={"Content-Type": "application/json"})
print(json.dumps(r.json(), indent=2, ensure_ascii=False))
```

或用 curl:

```bash
# 先获取 session（可选）
curl -s http://localhost:8001/sse &

# 调用工具
curl -s -X POST http://localhost:8001/messages \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"search","arguments":{"query":"lithium","days":7}}}' \
  | python -m json.tool
```

### 测试 PDF Server (8002)

```bash
curl -s -X POST http://localhost:8002/messages \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"extract_resources","arguments":{}}}' \
  | python -m json.tool
```

### 测试价格 Server (8003)

```bash
# 获取锂价
curl -s -X POST http://localhost:8003/messages \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"get_price","arguments":{"commodity":"lithium"}}}' \
  | python -m json.tool

# 获取铜价
curl -s -X POST http://localhost:8003/messages \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"get_price","arguments":{"commodity":"copper"}}}' \
  | python -m json.tool
```

---

## 项目结构

```
mining-agent/
├── servers/
│   ├── news_server.py     # MCP Server #1 (8001) — RSS 新闻搜索
│   ├── pdf_server.py      # MCP Server #2 (8002) — PDF 资源量提取
│   └── price_server.py    # MCP Server #3 (8003) — LME 商品价格
├── agent.py               # Agent Client — ReAct 编排 + Markdown 报告
├── mcp-config.json        # 标准 MCP 配置文件
├── docker-compose.yml     # Docker 一键启动
├── Dockerfile
├── requirements.txt
└── RUN.md                 # 本文件
```

---

## 可选：启用 Claude API 生成报告

Agent 默认在本地组装 Markdown 报告。如需由 Claude API 生成更精炼的报告：

```bash
export ANTHROPIC_API_KEY="sk-ant-..."   # 设置你的 API Key
python agent.py
```

Agent 检测到 `ANTHROPIC_API_KEY` 环境变量后会自动调用 Claude API。

---

## 故障排除

| 问题 | 解决方案 |
|------|----------|
| `Connection refused` 错误 | 确认 3 个 MCP Server 均已启动，端口 8001-8003 未被占用 |
| RSS 无数据 | 网络需能访问 `mining.com` 和 `feedburner.com` |
| PDF 提取失败 | 默认 Pilbara Minerals PDF URL 可能变更，可在 `pdf_server.py` 中更新 `DEFAULT_PDF_URL` |
| yfinance 无法连接 | Agent 会自动 fallback 到模拟价格，不影响运行 |
| `trafilatura` / `beautifulsoup4` 导入失败 | 确保安装了 `libxml2-dev` 和 `libxslt-dev`（Docker 镜像已包含）。如 PyPI 镜像缺少包，可改为 `pip install -i https://pypi.org/simple/ -r requirements.txt` |
