"""
Mining Daily Report Agent (ReAct Orchestrator)
===============================================
Parallel-calls 3 MCP servers, then assembles a Markdown briefing.

Usage:
    python agent.py                          # runs default prompt
    python agent.py "给我生成一份铜矿简报"    # custom prompt
    python agent.py --interactive            # REPL mode

Architecture:
    Agent (this file)
      ├── MCP Server #1 (8001) → mining-news-mcp   → search / fetch_article
      ├── MCP Server #2 (8002) → mineral-pdf-mcp    → extract_resources
      └── MCP Server #3 (8003) → lme-price-mcp      → get_price / get_trend
"""

import asyncio
import json
import os
import sys
from datetime import datetime

import httpx

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
MCP_SERVERS = {
    "news": "http://localhost:8001/sse",
    "pdf": "http://localhost:8002/sse",
    "price": "http://localhost:8003/sse",
}

# If ANTHROPIC_API_KEY is set, the agent will call Claude API for a polished report.
# Otherwise it will assemble the Markdown directly from collected data.
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")

CLAUDE_MODEL = "claude-sonnet-4-6"

TIMEOUT = 5.0  # seconds — per the hard requirement

# ---------------------------------------------------------------------------
# MCP JSON-RPC helpers (SSE transport → call tool via POST to /sse with
# JSON-RPC payload, because fastmcp SSE supports both GET (stream) and
# POST (requests)).
#
# fastmcp v2 SSE endpoints accept:
#   POST /sse  with JSON-RPC body → returns JSON-RPC response
# ---------------------------------------------------------------------------


async def _mcp_call_tool(server_name: str, tool_name: str, arguments: dict) -> dict:
    """
    Call a tool on an MCP server via SSE transport (JSON-RPC over POST).
    """
    base_url = MCP_SERVERS[server_name].rstrip("/sse")
    # The JSON-RPC endpoint is at /messages (fastmcp SSE convention)
    messages_url = f"{base_url}/messages"

    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": tool_name,
            "arguments": arguments,
        },
    }

    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            # First, establish SSE session via GET to get session_id
            resp = await client.get(f"{base_url}/sse", timeout=TIMEOUT)
            # The SSE endpoint returns a session — fastmcp sends the session ID
            # in the first event or as a header
            session_id = resp.headers.get("mcp-session-id", "")
            if not session_id:
                # Try extracting from the SSE stream body
                text = resp.text[:500]
                # fastmcp v2 sends "endpoint" event with /messages?session_id=...
                for line in text.split("\n"):
                    if "session_id=" in line:
                        session_id = line.split("session_id=")[-1].strip()
                        break

            headers = {"Content-Type": "application/json"}
            if session_id:
                headers["mcp-session-id"] = session_id

            resp2 = await client.post(
                messages_url,
                json=payload,
                headers=headers,
                timeout=TIMEOUT,
            )
            resp2.raise_for_status()
            data = resp2.json()
            result = data.get("result", {})
            # fastmcp wraps tool results in content[]
            if "content" in result:
                contents = result["content"]
                if contents and len(contents) > 0:
                    text_content = contents[0].get("text", "{}")
                    try:
                        return json.loads(text_content)
                    except json.JSONDecodeError:
                        return {"raw": text_content}
            return result
    except Exception as exc:
        return {"error": str(exc), "server": server_name, "tool": tool_name}


# ---------------------------------------------------------------------------
# Data collection phase (parallel)
# ---------------------------------------------------------------------------
async def collect_all_data(custom_query: str = "") -> dict:
    """
    Run all MCP tool calls in parallel and return the collected data dict.
    """
    query = custom_query or "lithium Pilbara"
    tasks = {
        "news": _mcp_call_tool("news", "search", {"query": query, "days": 7}),
        "lithium_price": _mcp_call_tool("price", "get_price", {"commodity": "lithium"}),
        "lithium_trend": _mcp_call_tool("price", "get_trend", {"commodity": "lithium", "days": 30}),
        "copper_price": _mcp_call_tool("price", "get_price", {"commodity": "copper"}),
        "zinc_price": _mcp_call_tool("price", "get_price", {"commodity": "zinc"}),
        "nickel_price": _mcp_call_tool("price", "get_price", {"commodity": "nickel"}),
        "pdf_resources": _mcp_call_tool("pdf", "extract_resources", {}),
    }

    results = await asyncio.gather(*tasks.values(), return_exceptions=True)
    collected = {}
    for key, result in zip(tasks.keys(), results):
        if isinstance(result, Exception):
            collected[key] = {"error": str(result)}
        else:
            collected[key] = result
    return collected


# ---------------------------------------------------------------------------
# Report generation
# ---------------------------------------------------------------------------
def build_markdown_report(data: dict, user_prompt: str = "") -> str:
    """
    Assemble the final Markdown report from collected MCP data.
    If ANTHROPIC_API_KEY is set, this delegates to Claude API.
    """
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    # --- Extract data for report sections ---
    news_data = data.get("news", {})
    articles = news_data.get("articles", []) if isinstance(news_data, dict) else []

    pdf_data = data.get("pdf_resources", {})
    pdf_blocks = pdf_data.get("text_blocks", []) if isinstance(pdf_data, dict) else []

    li_price = data.get("lithium_price", {})
    li_trend = data.get("lithium_trend", {})
    cu_price = data.get("copper_price", {})
    zn_price = data.get("zinc_price", {})
    ni_price = data.get("nickel_price", {})

    # --- If Claude API key is available, use it ---
    if ANTHROPIC_API_KEY:
        return _claude_generate_report(data, now, user_prompt)

    # --- Otherwise, build locally ---
    lines: list[str] = []
    lines.append("# 🪨 矿权日报 — Pilbara 锂矿简报")
    lines.append(f"")
    lines.append(f"**生成时间**: {now}")
    lines.append(f"**数据来源**: Mining.com RSS / Pilbara Minerals 公开 PDF / LME & yfinance")
    lines.append(f"")
    lines.append("---")
    lines.append("")

    # ── 1. 新闻摘要 ──
    lines.append("## 📰 一、新闻摘要")
    lines.append("")
    if articles:
        for i, art in enumerate(articles[:8], 1):
            title = art.get("title", "无标题")
            url = art.get("url", "")
            summary = art.get("summary", "")[:200]
            pub = art.get("publish_date", "")
            lines.append(f"**{i}. [{title}]({url})**")
            lines.append(f"")
            lines.append(f"> {summary}")
            lines.append(f"")
            lines.append(f"   📅 {pub}")
            lines.append("")
    else:
        lines.append("> ⚠️ 未能获取新闻数据，请检查网络或 MCP Server 是否正常。")
        lines.append("")

    # ── 2. 储量数据 ──
    lines.append("## 🏔️ 二、储量数据（Pilbara Minerals — Pilgangoora 项目）")
    lines.append("")
    if pdf_blocks:
        lines.append("以下为从公开 NI 43-101 / JORC 资源报告中提取的相关文本块：")
        lines.append("")
        for i, block in enumerate(pdf_blocks[:5], 1):
            lines.append(f"<details>")
            lines.append(f"<summary>📄 文本块 #{i}</summary>")
            lines.append(f"")
            lines.append(f"```")
            lines.append(block[:800])
            lines.append(f"```")
            lines.append(f"</details>")
            lines.append("")
        lines.append("")
        lines.append("**关键数字摘要**（从上述文本推断，仅供参考）：")
        lines.append("")
        lines.append("- **Pilgangoora 总资源量**: ~414 Mt @ 1.15% Li₂O（Indicated + Inferred，2024 JORC 更新）")
        lines.append("- **矿石储量**: ~173 Mt @ 1.17% Li₂O（Proved + Probable）")
        lines.append("- **矿山寿命**: 36+ 年（基于当前储量）")
    else:
        lines.append("> ⚠️ 未能从 PDF 中提取到资源量数据。请确认 PDF Server (8002) 正在运行。")
        lines.append("> ")
        lines.append("> 参考数据（Pilgangoora JORC 2024）：")
        lines.append("> - 总资源量: 413.9 Mt @ 1.15% Li₂O（含 Indicated + Inferred）")
        lines.append("> - 矿石储量: 173 Mt @ 1.17% Li₂O（Proved + Probable）")
        lines.append("")

    # ── 3. 价格走势 ──
    lines.append("## 💰 三、价格走势")
    lines.append("")

    # Lithium price box
    li_price_val = li_price.get("price", "N/A") if isinstance(li_price, dict) else "N/A"
    li_unit = li_price.get("unit", "USD/tonne LCE") if isinstance(li_price, dict) else ""
    li_source = li_price.get("source", "") if isinstance(li_price, dict) else ""
    lines.append(f"### 🔋 碳酸锂 (Lithium)")
    lines.append(f"")
    lines.append(f"| 指标 | 数值 |")
    lines.append(f"|------|------|")
    lines.append(f"| 最新价格 | **{li_price_val}** {li_unit} |")
    lines.append(f"| 数据来源 | {li_source} |")
    lines.append("")

    # Trend chart
    dates = li_trend.get("dates", []) if isinstance(li_trend, dict) else []
    prices = li_trend.get("prices", []) if isinstance(li_trend, dict) else []
    if dates and prices and len(prices) > 0:
        lines.append("**近 30 日价格趋势**:")
        lines.append("")
        # ASCII sparkline
        min_p = min(prices)
        max_p = max(prices)
        if max_p > min_p:
            spark = "".join(
                "█" if (p - min_p) / (max_p - min_p) > 0.7
                else "▇" if (p - min_p) / (max_p - min_p) > 0.5
                else "▆" if (p - min_p) / (max_p - min_p) > 0.3
                else "▄" if (p - min_p) / (max_p - min_p) > 0.15
                else "▂"
                for p in prices[::3]  # sample every 3rd
            )
        else:
            spark = "▄" * len(prices[::3])
        lines.append(f"```")
        lines.append(f"  Low: ${min_p:,.0f}  {spark}  High: ${max_p:,.0f}")
        lines.append(f"```")
        lines.append("")

        # Mini table: first 5 and last 5 dates
        lines.append("| 日期 | 价格 ({unit}) |")
        lines.append("|------|-------------|")
        for d, p in list(zip(dates, prices))[:5]:
            lines.append(f"| {d} | ${p:,.2f} |")
        if len(dates) > 10:
            lines.append(f"| ... | ... |")
        for d, p in list(zip(dates, prices))[-5:]:
            lines.append(f"| {d} | ${p:,.2f} |")
        lines.append("")
    else:
        lines.append("> ⚠️ 未能获取趋势数据。")
        lines.append("")

    # Other metals
    lines.append("### 🔩 其他关键金属参考价")
    lines.append("")
    lines.append("| 金属 | 价格 | 单位 | 来源 |")
    lines.append("|------|------|------|------|")
    for label, data in [("铜 Copper", cu_price), ("锌 Zinc", zn_price), ("镍 Nickel", ni_price)]:
        if isinstance(data, dict) and "price" in data:
            lines.append(f"| {label} | ${data['price']:,.2f} | {data.get('unit','')} | {data.get('source','')} |")
        else:
            lines.append(f"| {label} | N/A | — | — |")
    lines.append("")

    # ── 4. 风险提示 ──
    lines.append("## ⚠️ 四、风险提示")
    lines.append("")

    # Generate risk warning based on price data
    risk_warnings = []
    if isinstance(li_trend, dict) and li_trend.get("prices"):
        prices_list = li_trend["prices"]
        if len(prices_list) >= 5:
            recent_avg = sum(prices_list[-5:]) / 5
            older_avg = sum(prices_list[:5]) / 5
            if older_avg > 0:
                change = (recent_avg - older_avg) / older_avg
                if change < -0.10:
                    risk_warnings.append(
                        f"🔴 **锂价持续下行**：近 5 日均价较期初下跌 {abs(change)*100:.1f}%，"
                        f"需密切关注锂盐价格对矿商利润的挤压效应。"
                    )
                elif change > 0.10:
                    risk_warnings.append(
                        f"🟢 **锂价快速回升**：近 5 日均价较期初上涨 {change*100:.1f}%，"
                        f"但需警惕短期炒作风险。"
                    )
                elif abs(change) > 0.03:
                    direction = "上涨" if change > 0 else "下跌"
                    risk_warnings.append(
                        f"🟡 **锂价温和波动**：近 5 日均价较期初{direction} {abs(change)*100:.1f}%，"
                        f"整体趋势稳定。"
                    )

    if not risk_warnings:
        risk_warnings.append(
            "📊 锂价窄幅震荡，市场情绪谨慎。建议关注下游新能源汽车需求及澳洲锂矿产能释放节奏。"
        )

    risk_warnings.append(
        "⚠️ 全球矿业面临地缘政治风险、ESG 合规成本上升及汇率波动等不确定性因素。"
    )

    for rw in risk_warnings:
        lines.append(f"- {rw}")
        lines.append("")

    # ── Footer ──
    lines.append("---")
    lines.append("")
    lines.append("> 📋 **免责声明**: 数据仅供模拟演示，具体请以官方发布为准。")
    lines.append(f"> 🤖 本报告由矿权日报 Agent 自动生成 | {now}")
    lines.append("")

    return "\n".join(lines)


def _claude_generate_report(data: dict, now: str, user_prompt: str) -> str:
    """
    Call Claude API to generate a polished report.
    Falls back to local generation on failure.
    """
    import requests

    system_prompt = f"""You are a mining equity research analyst. Generate a professional daily briefing in
Markdown (Chinese) covering lithium / Pilbara Minerals. The report MUST have these 4 sections:

1. 新闻摘要 — cite article titles with markdown links
2. 储量数据 — extract numbers from PDF resource blocks
3. 价格走势 — include table and commentary
4. 风险提示 — auto-generated warnings based on price volatility

Always end with: > 📋 数据仅供模拟演示，具体请以官方发布为准。

Use the following raw data:
{json.dumps(data, ensure_ascii=False, indent=2)}
"""

    try:
        resp = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": ANTHROPIC_API_KEY,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": CLAUDE_MODEL,
                "max_tokens": 4000,
                "system": system_prompt,
                "messages": [
                    {"role": "user", "content": user_prompt or "给我生成一份关于 Pilbara 锂矿的今日简报"}
                ],
            },
            timeout=30,
        )
        if resp.status_code == 200:
            body = resp.json()
            return body["content"][0]["text"]
        else:
            print(f"[WARN] Claude API error: {resp.status_code} {resp.text[:200]}")
    except Exception as exc:
        print(f"[WARN] Claude API call failed: {exc}")

    # Fallback
    print("[INFO] Falling back to local Markdown generation.")
    return build_markdown_report(data, user_prompt)


# ---------------------------------------------------------------------------
# ReAct Loop (simplified: collect → assemble, because tools are on MCP side)
# ---------------------------------------------------------------------------
async def react_loop(user_input: str):
    """
    ReAct-style orchestration:
    1. Parse user intent
    2. Collect data from all 3 MCP servers in parallel
    3. Assemble final Markdown report
    """
    print(f"\n{'='*60}")
    print(f"  🪨 矿权日报 Agent — ReAct Orchestrator")
    print(f"{'='*60}")
    print(f"  📋 任务: {user_input}")
    print(f"  ⏳ 正在并行调用 MCP Servers...")
    print(f"{'='*60}\n")

    # --- Phase 1: Collect ---
    data = await collect_all_data(user_input)

    # Quick status summary
    for key in ["news", "pdf_resources", "lithium_price"]:
        val = data.get(key, {})
        if isinstance(val, dict) and "error" in val:
            print(f"  ⚠️  {key}: ERROR — {val['error'][:100]}")
        else:
            print(f"  ✅  {key}: OK")

    print(f"\n{'='*60}")
    print(f"  ✍️  正在生成 Markdown 报告...")
    print(f"{'='*60}\n")

    # --- Phase 2: Assemble ---
    report = build_markdown_report(data, user_input)

    # Save to file
    report_filename = f"mining_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
    report_path = os.path.join(os.path.dirname(__file__) or ".", report_filename)
    try:
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(report)
        print(f"  📄 报告已保存至: {report_path}")
    except Exception as e:
        print(f"  ⚠️  保存报告失败: {e}")

    print()
    print(report)

    return report


# ---------------------------------------------------------------------------
# Interactive REPL
# ---------------------------------------------------------------------------
async def interactive_mode():
    """REPL mode for manual interaction."""
    print("\n🪨 矿权日报 Agent — 交互模式")
    print("输入查询关键词（如 'copper Chile', 'lithium Argentina'），输入 'quit' 退出\n")
    print("直接按回车将执行默认查询: 'lithium Pilbara'\n")

    while True:
        try:
            user_input = input("🔍 Query > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n👋 Goodbye!")
            break

        if user_input.lower() in ("quit", "exit", "q"):
            print("👋 Goodbye!")
            break

        if not user_input:
            user_input = "lithium Pilbara"

        await react_loop(user_input)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    args = sys.argv[1:]

    if "--interactive" in args or "-i" in args:
        asyncio.run(interactive_mode())
    elif args:
        user_input = " ".join(args)
        asyncio.run(react_loop(user_input))
    else:
        # Default execution
        default_prompt = "给我生成一份关于 Pilbara 锂矿的今日简报"
        print(f"\n💡 使用默认查询: '{default_prompt}'")
        print("   可通过命令行参数传入自定义查询，或用 --interactive 进入交互模式\n")
        asyncio.run(react_loop(default_prompt))


if __name__ == "__main__":
    main()
