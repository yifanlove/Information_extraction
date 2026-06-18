"""
周报生成脚本
读取提取结果 JSON，计算聚合统计，调用 LLM 生成趋势分析，输出 Markdown 周报
"""

import json
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from openai import OpenAI

from extract_schema import PRIMARY_CATEGORIES, RESOLUTION_STATUSES, SENTIMENTS

# ============================================================
# 配置
# ============================================================

EXTRACTIONS_FILE = Path(__file__).parent / "output" / f"extractions_{datetime.now().strftime('%Y-%m-%d')}.json"
OUTPUT_DIR = Path(__file__).parent / "output"
OUTPUT_FILE = OUTPUT_DIR / f"weekly_report_{datetime.now().strftime('%Y-%m-%d')}.md"

MODEL = "deepseek-v4-flash"


def load_extractions(filepath: Path) -> list[dict]:
    """加载提取结果"""
    if not filepath.exists():
        print(f"错误：找不到提取结果文件 {filepath}")
        print("请先运行 extract_conversations.py")
        sys.exit(1)
    with open(filepath, "r", encoding="utf-8") as f:
        return json.load(f)


# ============================================================
# 统计函数（纯 Python）
# ============================================================

def compute_section1_overview(data: list[dict]) -> str:
    """一、总体概览"""
    total = len(data)

    # 解决率（已解决 + 部分解决 + 仅咨询 + 仅反馈）
    resolved_statuses = {"已解决", "部分解决", "仅咨询", "仅反馈"}
    resolved = sum(1 for d in data if d.get("resolution_status") in resolved_statuses)
    resolved_rate = resolved / total * 100 if total else 0

    # 待跟进
    pending = sum(1 for d in data if d.get("required_follow_up"))

    # 平均轮次
    avg_turns = sum(d.get("turn_count", 0) for d in data) / total if total else 0

    # 渠道分布
    channel_counter = Counter(d.get("channel") for d in data)

    # 客服分布
    agents = Counter(d.get("agent") for d in data)

    # 复杂场景
    multi_issue = sum(1 for d in data if len(d.get("issues_list", [])) > 0)
    escalated = sum(1 for d in data if d.get("is_escalated"))
    info_incomplete = sum(1 for d in data if d.get("info_completeness") != "完整")
    follow_up = pending

    lines = [
        "## 一、总体概览",
        "",
        f"- **对话总数**：{total}",
        f"- **已解决率**：{resolved_rate:.1f}%（{resolved}/{total}）",
        f"- **待跟进数**：{pending}",
        f"- **平均对话轮次**：{avg_turns:.1f}",
        f"- **渠道分布**：在线 {channel_counter.get('在线', 0)} 通 / 电话 {channel_counter.get('电话', 0)} 通",
        f"- **涉及客服**：{len(agents)} 人（{'、'.join(f'{k} {v}通' for k, v in agents.items())}）",
        "",
        "### 复杂场景概览",
        "",
        f"| 场景 | 数量 |",
        f"|------|------|",
        f"| 🔀 多诉求 | {multi_issue} |",
        f"| 🔄 转接 | {escalated} |",
        f"| ❓ 信息缺失 | {info_incomplete} |",
        f"| ⏳ 待跟进 | {follow_up} |",
        f"| 😡 愤怒用户 | {sum(1 for d in data if d.get('user_expressed_anger'))} |",
        f"| 🚪 流失风险 | {sum(1 for d in data if d.get('user_threatened_churn'))} |",
        f"| 🔁 重复投诉 | {sum(1 for d in data if d.get('is_recurring_complaint'))} |",
        "",
    ]
    return "\n".join(lines)


def compute_section2_categories(data: list[dict]) -> str:
    """二、问题分类分布"""
    cat_counter = Counter(d.get("primary_category") for d in data)

    lines = [
        "## 二、问题分类分布",
        "",
        "| 分类 | 数量 | 占比 | 已解决 | 未解决 |",
        "|------|------|------|--------|--------|",
    ]

    total = len(data)
    for cat in PRIMARY_CATEGORIES:
        count = cat_counter.get(cat, 0)
        pct = count / total * 100 if total else 0
        cat_data = [d for d in data if d.get("primary_category") == cat]
        resolved = sum(1 for d in cat_data if d.get("resolution_status") in {"已解决", "部分解决", "仅咨询", "仅反馈"})
        unresolved = count - resolved
        if count > 0:
            lines.append(f"| {cat} | {count} | {pct:.1f}% | {resolved} | {unresolved} |")

    # 次要分类统计
    secondary_all = []
    for d in data:
        secondary_all.extend(d.get("secondary_categories", []))
    if secondary_all:
        sec_counter = Counter(secondary_all)
        lines.append("")
        lines.append("### 次要分类（多诉求对话中的额外类别）")
        lines.append("")
        lines.append("| 分类 | 出现次数 |")
        lines.append("|------|----------|")
        for cat, count in sec_counter.most_common():
            lines.append(f"| {cat} | {count} |")

    lines.append("")
    return "\n".join(lines)


def compute_section3_sentiment(data: list[dict]) -> str:
    """三、用户情绪分析"""
    initial = Counter(d.get("user_sentiment_initial") for d in data)
    final = Counter(d.get("user_sentiment_final") for d in data)

    # 情绪改善率
    improved = sum(1 for d in data if d.get("sentiment_trajectory") == "improved")
    worsened = sum(1 for d in data if d.get("sentiment_trajectory") == "worsened")
    total = len(data)

    # 高风险对话
    high_risk = [d for d in data if d.get("user_sentiment_initial") == "angry" or d.get("user_sentiment_final") == "angry"]

    # 流失风险
    churn_risk = [d for d in data if d.get("user_threatened_churn")]

    lines = [
        "## 三、用户情绪分析",
        "",
        "### 情绪分布",
        "",
        "| 情绪 | 初始 | 最终 | 变化 |",
        "|------|------|------|------|",
    ]
    for s in SENTIMENTS:
        i_count = initial.get(s, 0)
        f_count = final.get(s, 0)
        delta = f_count - i_count
        sign = "+" if delta > 0 else ""
        lines.append(f"| {s} | {i_count} | {f_count} | {sign}{delta} |")

    lines.extend([
        "",
        f"- **情绪改善率**：{improved}/{total}（{improved/total*100:.1f}%）",
        f"- **情绪恶化数**：{worsened} 例",
        "",
    ])

    # 愤怒原因汇总
    anger_triggers = []
    for d in data:
        anger_triggers.extend(d.get("user_anger_triggers", []))
    if anger_triggers:
        trigger_counter = Counter(anger_triggers)
        lines.append("### 愤怒触发原因")
        lines.append("")
        for trigger, count in trigger_counter.most_common():
            lines.append(f"- {trigger}：{count} 次")

    lines.append("")

    if high_risk:
        lines.append("### 🔴 高风险对话（含愤怒情绪）")
        lines.append("")
        lines.append("| ID | 客服 | 问题摘要 | 初始情绪 | 最终情绪 | 轨迹 |")
        lines.append("|----|------|----------|----------|----------|------|")
        for d in high_risk:
            lines.append(
                f"| {d['conversation_id']} | {d['agent']} | {d.get('user_issue_summary', '')[:30]} | "
                f"{d.get('user_sentiment_initial')} | {d.get('user_sentiment_final')} | "
                f"{d.get('sentiment_trajectory')} |"
            )
        lines.append("")

    if churn_risk:
        lines.append("### 🚪 流失风险对话")
        lines.append("")
        lines.append("| ID | 客服 | 问题摘要 | 原因 |")
        lines.append("|----|------|----------|------|")
        for d in churn_risk:
            lines.append(
                f"| {d['conversation_id']} | {d['agent']} | {d.get('user_issue_summary', '')[:30]} | "
                f"{'重复投诉' if d.get('is_recurring_complaint') else '表达了离开意愿'} |"
            )
        lines.append("")

    return "\n".join(lines)


def compute_section4_agents(data: list[dict]) -> str:
    """四、客服绩效"""
    agent_groups = defaultdict(list)
    for d in data:
        agent_groups[d["agent"]].append(d)

    lines = [
        "## 四、客服绩效",
        "",
        "| 客服 | 处理量 | 已解决率 | 平均轮次 | 情绪改善数 | 转接数 | 安抚愤怒成功率 |",
        "|------|--------|----------|----------|------------|--------|----------------|",
    ]

    resolved_set = {"已解决", "部分解决", "仅咨询", "仅反馈"}
    for agent, items in sorted(agent_groups.items()):
        total = len(items)
        resolved = sum(1 for d in items if d.get("resolution_status") in resolved_set)
        rate = resolved / total * 100 if total else 0
        avg_turns = sum(d.get("turn_count", 0) for d in items) / total if total else 0
        improved = sum(1 for d in items if d.get("sentiment_trajectory") == "improved")
        escalated = sum(1 for d in items if d.get("is_escalated"))

        # 安抚成功率 = 面对愤怒用户时情绪改善的比例
        angry_items = [d for d in items if d.get("user_sentiment_initial") == "angry"]
        if angry_items:
            soothed = sum(1 for d in angry_items if d.get("sentiment_trajectory") == "improved")
            soothe_rate = f"{soothed/len(angry_items)*100:.0f}%（{len(angry_items)}例）"
        else:
            soothe_rate = "-"

        lines.append(
            f"| {agent} | {total} | {rate:.0f}% | {avg_turns:.1f} | {improved} | {escalated} | {soothe_rate} |"
        )

    lines.append("")
    return "\n".join(lines)


def compute_section5_focus(data: list[dict]) -> str:
    """五、重点关注"""
    lines = ["## 五、重点关注", ""]

    # 待跟进
    pending = [d for d in data if d.get("required_follow_up")]
    if pending:
        lines.append("### ⏳ 待跟进事项")
        lines.append("")
        lines.append("| ID | 客服 | 问题摘要 | 跟进原因 |")
        lines.append("|----|------|----------|----------|")
        for d in pending:
            lines.append(
                f"| {d['conversation_id']} | {d['agent']} | "
                f"{d.get('user_issue_summary', '')[:30]} | "
                f"{d.get('follow_up_reason', '')[:40]} |"
            )
        lines.append("")

    # 重复投诉
    recurring = [d for d in data if d.get("is_recurring_complaint")]
    if recurring:
        lines.append("### 🔁 重复投诉案例（品控预警）")
        lines.append("")
        for d in recurring:
            lines.append(f"- **{d['conversation_id']}**：{d.get('user_issue_summary', '')}")
        lines.append("")

    # 情绪恶化
    worsened = [d for d in data if d.get("sentiment_trajectory") == "worsened"]
    if worsened:
        lines.append("### 📉 情绪恶化案例")
        lines.append("")
        for d in worsened:
            lines.append(
                f"- **{d['conversation_id']}**：{d.get('user_sentiment_initial')} → {d.get('user_sentiment_final')}，"
                f"{d.get('user_issue_summary', '')}"
            )
        lines.append("")

    # 用户建议
    suggestions = [d for d in data if d.get("has_suggestion")]
    if suggestions:
        lines.append("### 💡 用户建议/反馈汇总")
        lines.append("")
        for d in suggestions:
            lines.append(f"- **{d['conversation_id']}**：{d.get('user_issue_summary', '')}")
        lines.append("")

    # 需要管理者关注的
    attention = [d for d in data if d.get("needs_manager_attention")]
    if attention:
        lines.append("### ⚠ 需要管理者关注")
        lines.append("")
        for d in attention:
            reasons = []
            if d.get("is_recurring_complaint"):
                reasons.append("重复投诉")
            if d.get("user_threatened_churn"):
                reasons.append("流失风险")
            if d.get("primary_category") == "账号安全":
                reasons.append("安全隐私")
            if d.get("is_high_risk"):
                reasons.append("高风险")
            lines.append(f"- **{d['conversation_id']}**（{', '.join(reasons)}）：{d.get('user_issue_summary', '')}")
        lines.append("")

    if not pending and not recurring and not worsened and not suggestions and not attention:
        lines.append("本周无特别需要关注的事项。")
        lines.append("")

    return "\n".join(lines)


# ============================================================
# LLM 生成第六节
# ============================================================

INSIGHTS_SYSTEM_PROMPT = """你是客服运营分析专家。根据本周客服对话的统计数据，生成趋势分析和改进建议。

请直接输出 Markdown 格式的以下四个小节，不要包含其他内容：

## 六、趋势与改进建议

### 6.1 本周高频问题
- 列出本周出现最多的问题类型，简要说明

### 6.2 流程优化建议
- 基于数据发现的问题，给出 2-3 条具体的流程优化建议

### 6.3 客服培训建议
- 基于客服表现数据，给出 2-3 条培训方向建议

### 6.4 产品改进方向
- 基于用户反馈和投诉，指出可能的改进方向"""


def generate_section6_insights(data: list[dict]) -> str:
    """调用 LLM 生成第六节：趋势与改进建议"""

    # 准备统计摘要
    total = len(data)

    # 分类分布
    cat_counter = Counter(d.get("primary_category") for d in data)
    cat_summary = "\n".join(f"- {cat}: {count} 次" for cat, count in cat_counter.most_common())

    # 情绪统计
    initial = Counter(d.get("user_sentiment_initial") for d in data)
    final = Counter(d.get("user_sentiment_final") for d in data)
    improved = sum(1 for d in data if d.get("sentiment_trajectory") == "improved")
    anger_count = sum(1 for d in data if d.get("user_expressed_anger"))

    # 客服统计
    agent_groups = defaultdict(list)
    for d in data:
        agent_groups[d["agent"]].append(d)
    agent_summary = "\n".join(
        f"- {agent}: {len(items)} 通对话"
        for agent, items in sorted(agent_groups.items())
    )

    # 待跟进
    pending_list = [d for d in data if d.get("required_follow_up")]
    pending_summary = "\n".join(
        f"- {d['conversation_id']}: {d.get('user_issue_summary', '')}（{d.get('follow_up_reason', '')}）"
        for d in pending_list
    ) if pending_list else "无"

    # 用户建议
    suggestion_list = [d for d in data if d.get("has_suggestion")]
    suggestion_summary = "\n".join(
        f"- {d['conversation_id']}: {d.get('user_issue_summary', '')}"
        for d in suggestion_list
    ) if suggestion_list else "无"

    # 愤怒触发原因
    anger_triggers = []
    for d in data:
        anger_triggers.extend(d.get("user_anger_triggers", []))
    triggers_summary = "\n".join(f"- {t}: {c} 次" for t, c in Counter(anger_triggers).most_common()) if anger_triggers else "无"

    # 流失风险
    churn_list = [d for d in data if d.get("user_threatened_churn")]
    churn_summary = "\n".join(
        f"- {d['conversation_id']}: {d.get('user_issue_summary', '')}"
        for d in churn_list
    ) if churn_list else "无"

    user_message = f"""## 本周数据摘要

- 对话总数：{total}
- 已解决率：{sum(1 for d in data if d.get("resolution_status") in ("已解决", "部分解决", "仅咨询", "仅反馈"))/total*100:.1f}%
- 待跟进数：{len(pending_list)}
- 愤怒用户数：{anger_count}
- 流失风险数：{len(churn_list)}

### 问题分类分布
{cat_summary}

### 情绪统计
- 初始：{dict(initial)}
- 最终：{dict(final)}
- 情绪改善：{improved} 例

### 客服处理量
{agent_summary}

### 待跟进事项
{pending_summary}

### 用户建议
{suggestion_summary}

### 愤怒触发原因
{triggers_summary}

### 流失风险
{churn_summary}

请基于以上数据生成趋势分析和改进建议。"""

    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        return (
            "## 六、趋势与改进建议\n\n"
            "> ⚠ 未设置 DEEPSEEK_API_KEY，无法生成 AI 趋势分析。"
            "以下为基于统计数据的简要分析：\n\n"
            "### 6.1 本周高频问题\n"
            f"- 最多的问题类型是：{cat_counter.most_common(1)[0][0] if cat_counter else 'N/A'}\n\n"
            "### 6.2 流程优化建议\n- 请设置 API Key 后重新运行以获取详细建议\n\n"
            "### 6.3 客服培训建议\n- 请设置 API Key 后重新运行以获取详细建议\n\n"
            "### 6.4 产品改进方向\n- 请设置 API Key 后重新运行以获取详细建议\n\n"
        )

    client = OpenAI(api_key=api_key, base_url="https://api.deepseek.com")

    try:
        response = client.chat.completions.create(
            model=MODEL,
            messages=[
                {"role": "system", "content": INSIGHTS_SYSTEM_PROMPT},
                {"role": "user", "content": user_message},
            ],
            temperature=0.3,
        )
        return response.choices[0].message.content
    except Exception as e:
        print(f"生成趋势分析时出错: {e}")
        return (
            "## 六、趋势与改进建议\n\n"
            f"> ⚠ 生成失败：{e}。以下为简要统计：\n\n"
            f"### 6.1 本周高频问题\n- 最多问题类型：{cat_counter.most_common(1)[0][0] if cat_counter else 'N/A'}\n\n"
            "### 6.2-6.4\n- 请检查 API 配置后重试\n\n"
        )


# ============================================================
# 第七节：附录摘要表
# ============================================================

def compute_section7_appendix(data: list[dict]) -> str:
    """七、附录：全部对话摘要表"""
    lines = [
        "## 七、附录：全部对话摘要表",
        "",
        "| ID | 渠道 | 客服 | 分类 | 问题摘要 | 状态 | 初始→最终情绪 | 复杂标记 |",
        "|----|------|------|------|----------|------|---------------|----------|",
    ]

    for d in data:
        complex_flags = []
        if len(d.get("issues_list", [])) > 0:
            complex_flags.append("多诉求")
        if d.get("is_escalated"):
            complex_flags.append("转接")
        if d.get("has_topic_switch"):
            complex_flags.append("话题切换")
        if d.get("required_follow_up"):
            complex_flags.append("待跟进")
        if d.get("is_recurring_complaint"):
            complex_flags.append("重复投诉")
        if d.get("user_expressed_anger"):
            complex_flags.append("😡")
        if d.get("user_threatened_churn"):
            complex_flags.append("🚪")

        flags_str = " ".join(complex_flags) if complex_flags else "-"

        lines.append(
            f"| {d['conversation_id']} | {d['channel']} | {d['agent']} | "
            f"{d.get('primary_category', '')} | {d.get('user_issue_summary', '')[:25]} | "
            f"{d.get('resolution_status', '')} | "
            f"{d.get('user_sentiment_initial', '')}→{d.get('user_sentiment_final', '')} | "
            f"{flags_str} |"
        )

    lines.append("")
    return "\n".join(lines)


# ============================================================
# 主流程
# ============================================================

def main():
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    print("加载提取结果...")
    data = load_extractions(EXTRACTIONS_FILE)

    # 检查是否有提取错误
    errors = [d for d in data if d.get("_extraction_error")]
    if errors:
        print(f"⚠ 警告：{len(errors)} 条对话提取失败，将跳过")

    valid_data = [d for d in data if not d.get("_extraction_error")]
    if not valid_data:
        print("错误：没有有效的提取结果")
        sys.exit(1)

    print(f"共 {len(valid_data)} 条有效数据，开始生成报告...")

    # 生成各节
    section1 = compute_section1_overview(valid_data)
    section2 = compute_section2_categories(valid_data)
    section3 = compute_section3_sentiment(valid_data)
    section4 = compute_section4_agents(valid_data)
    section5 = compute_section5_focus(valid_data)

    print("  调用 LLM 生成趋势分析...")
    section6 = generate_section6_insights(valid_data)

    section7 = compute_section7_appendix(valid_data)

    # 组装完整报告
    report_date = datetime.now().strftime("%Y-%m-%d")
    report = f"""# 客服对话周报

**报告周期：** {report_date}
**生成时间：** {datetime.now().strftime('%Y-%m-%d %H:%M')}

---

{section1}

---

{section2}

---

{section3}

---

{section4}

---

{section5}

---

{section6}

---

{section7}

---

> 🤖 本报告由自动化工具生成，如有疑问请联系技术团队。
"""

    # 保存
    OUTPUT_DIR.mkdir(exist_ok=True)
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        f.write(report)

    print(f"报告已保存到: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
