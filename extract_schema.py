"""
客服对话提取 — Schema 定义、验证、Prompt 模板
"""

import json
import re
from typing import Any

# ============================================================
# 一、Enum 定义
# ============================================================

PRIMARY_CATEGORIES = [
    "商品质量问题",
    "退款退货",
    "物流配送",
    "账号安全",
    "优惠券促销",
    "产品咨询",
    "订单操作",
    "投诉建议",
    "无实质问题",
]

RESOLUTION_STATUSES = [
    "已解决",
    "部分解决",
    "待跟进",
    "已转接",
    "未解决",
    "仅咨询",
    "仅反馈",
]

RESOLUTION_ACTIONS = [
    "退款退货处理",
    "换货补发",
    "信息解答",
    "订单操作",
    "转接处理",
    "补偿安抚",
    "建议反馈",
    "问题排查中",
    "承诺回访",
    "未处理",
]

SENTIMENTS = ["angry", "negative", "neutral", "positive"]

TRAJECTORIES = [
    "improved",
    "stable_neutral",
    "stable_negative",
    "stable_positive",
    "worsened",
]

SATISFACTION_LEVELS = ["satisfied", "neutral", "dissatisfied", "unclear"]

INFO_COMPLETENESS = ["完整", "部分缺失", "严重缺失"]

URGENCY_LEVELS = ["urgent", "normal", "low"]

COMPLEXITY_LEVELS = ["simple", "moderate", "complex"]

ESCALATION_TYPES = ["用户主动要求转接", "客服主动转接", None]

# ============================================================
# 二、JSON Schema（用于 OpenAI function calling）
# ============================================================

EXTRACTION_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        # --- 问题诊断 ---
        "primary_category": {
            "type": "string",
            "enum": PRIMARY_CATEGORIES,
            "description": "最主要的对话分类。选择最匹配用户核心诉求的类别",
        },
        "secondary_categories": {
            "type": "array",
            "items": {"type": "string", "enum": PRIMARY_CATEGORIES},
            "description": "次要分类。当对话涉及多个独立问题时必填，否则为空数组",
        },
        "user_issue_summary": {
            "type": "string",
            "description": "用户核心诉求的一句话摘要。如有多个诉求，选最主要的",
        },
        "issues_list": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "issue_summary": {
                        "type": "string",
                        "description": "该子问题的摘要",
                    },
                    "category": {
                        "type": "string",
                        "enum": PRIMARY_CATEGORIES,
                        "description": "该子问题的分类",
                    },
                    "is_resolved": {
                        "type": "boolean",
                        "description": "该子问题是否在对话中得到解决",
                    },
                },
                "required": ["issue_summary", "category", "is_resolved"],
            },
            "description": "当对话包含多个独立问题时逐一列出。单问题对话可为空数组",
        },
        "info_completeness": {
            "type": "string",
            "enum": INFO_COMPLETENESS,
            "description": "用户是否提供了足够解决问题的信息（订单号、产品信息等）",
        },
        "missing_info_detail": {
            "type": ["string", "null"],
            "description": "info_completeness 不为'完整'时，说明缺失了什么",
        },
        "references_previous_conversation": {
            "type": "boolean",
            "description": "是否引用或暗示了之前发生的对话",
        },
        "issue_urgency": {
            "type": "string",
            "enum": URGENCY_LEVELS,
            "description": "问题紧急程度",
        },
        "issue_complexity": {
            "type": "string",
            "enum": COMPLEXITY_LEVELS,
            "description": "问题复杂度。多问题、需跨部门协同 → complex",
        },
        # --- 解决评估 ---
        "resolution_status": {
            "type": "string",
            "enum": RESOLUTION_STATUSES,
            "description": "解决状态。纯建议/反馈用'仅反馈'，纯咨询用'仅咨询'",
        },
        "resolution_summary": {
            "type": "string",
            "description": "解决方案描述",
        },
        "resolution_action": {
            "type": "string",
            "enum": RESOLUTION_ACTIONS,
            "description": "采取的具体行动",
        },
        "is_escalated": {
            "type": "boolean",
            "description": "是否发生了转接",
        },
        "escalation_type": {
            "type": ["string", "null"],
            "enum": ESCALATION_TYPES,
            "description": "转接类型。未转接时为 null",
        },
        "required_follow_up": {
            "type": "boolean",
            "description": "对话结束后是否仍需跟进",
        },
        "follow_up_reason": {
            "type": ["string", "null"],
            "description": "跟进原因",
        },
        "has_topic_switch": {
            "type": "boolean",
            "description": "对话中是否发生话题切换",
        },
        # --- 用户情绪 ---
        "user_sentiment_initial": {
            "type": "string",
            "enum": SENTIMENTS,
            "description": "对话开始时的用户情绪",
        },
        "user_sentiment_final": {
            "type": "string",
            "enum": SENTIMENTS,
            "description": "对话结束时的用户情绪",
        },
        "sentiment_trajectory": {
            "type": "string",
            "enum": TRAJECTORIES,
            "description": "情绪变化轨迹",
        },
        "user_satisfaction_indicator": {
            "type": "string",
            "enum": SATISFACTION_LEVELS,
            "description": "推断的用户满意度",
        },
        "user_expressed_anger": {
            "type": "boolean",
            "description": "是否出现了愤怒词汇",
        },
        "user_anger_triggers": {
            "type": "array",
            "items": {"type": "string"},
            "description": "愤怒触发原因列表。无愤怒时为空数组",
        },
        "user_threatened_churn": {
            "type": "boolean",
            "description": "是否表达离开/不再使用的意图",
        },
        "is_recurring_complaint": {
            "type": "boolean",
            "description": "是否提到同一问题之前发生过",
        },
        # --- 运营指标 ---
        "order_ids_mentioned": {
            "type": "array",
            "items": {"type": "string"},
            "description": "对话中提到的所有订单号",
        },
        "product_mentioned": {
            "type": ["string", "null"],
            "description": "涉及的产品名称",
        },
        "compensation_offered": {
            "type": "boolean",
            "description": "是否提供了补偿",
        },
        "compensation_detail": {
            "type": ["string", "null"],
            "description": "补偿具体内容",
        },
        "has_suggestion": {
            "type": "boolean",
            "description": "用户是否提出了产品/服务改进建议",
        },
        # --- 客服表现 ---
        "agent_acknowledged_emotion": {
            "type": "boolean",
            "description": "客服是否认可/安抚了用户情绪",
        },
        "agent_apologized": {
            "type": "boolean",
            "description": "客服是否道歉",
        },
        "agent_provided_clear_next_steps": {
            "type": "boolean",
            "description": "是否给出了明确的下一步操作说明",
        },
        "tags": {
            "type": "array",
            "items": {"type": "string"},
            "description": "自由标签",
        },
    },
    "required": [
        "primary_category",
        "secondary_categories",
        "user_issue_summary",
        "issues_list",
        "info_completeness",
        "missing_info_detail",
        "references_previous_conversation",
        "issue_urgency",
        "issue_complexity",
        "resolution_status",
        "resolution_summary",
        "resolution_action",
        "is_escalated",
        "escalation_type",
        "required_follow_up",
        "follow_up_reason",
        "has_topic_switch",
        "user_sentiment_initial",
        "user_sentiment_final",
        "sentiment_trajectory",
        "user_satisfaction_indicator",
        "user_expressed_anger",
        "user_anger_triggers",
        "user_threatened_churn",
        "is_recurring_complaint",
        "order_ids_mentioned",
        "product_mentioned",
        "compensation_offered",
        "compensation_detail",
        "has_suggestion",
        "agent_acknowledged_emotion",
        "agent_apologized",
        "agent_provided_clear_next_steps",
        "tags",
    ],
}

# ============================================================
# 三、System Prompt
# ============================================================

SYSTEM_PROMPT = """你是客服对话分析助手。从客服与用户的对话记录中提取结构化信息，用于生成客服主管的周报。

## 提取原则
1. 基于事实提取，不要臆测对话中未出现的信息。不确定的字段填 null（字符串类型）或 false（布尔类型）或空数组
2. 分类要精准，优先选择最匹配的类别
3. 多诉求对话必须在 issues_list 中逐一列出各子问题，并在 secondary_categories 中列出次要分类
4. 情绪判断基于用户用词强度，不止看首尾，还要看转折点
5. 对话无实质问题（如只打招呼、只说"我想想"就结束）→ primary_category = "无实质问题", resolution_status = "未解决"
6. 纯建议/反馈（只提建议，没有要解决的问题）→ primary_category = "投诉建议", resolution_status = "仅反馈"

## 情绪判断指南
- angry：出现"破"、"智障"、"垃圾"、"投诉"、"！！！"等强烈负面词汇
- negative：出现"等了好久"、"半天"、"搞半天"、"行吧"、"算了"、"好吧"等表达不满/无奈的词
- neutral：不带情绪的陈述事实
- positive：出现"谢谢"、"好的"、"明白了"等表达满意/感谢的词

## 满意度判断指南
- satisfied：用户最后表达了感谢或明确的肯定（"谢谢"、"好的"）
- dissatisfied：用户最后仍表达不满、愤怒，或用"行吧"、"算了"等勉强接受
- neutral：中间状态
- unclear：对话结束时无法判断用户感受（如用户只说了"你好"就结束）

## info_completeness 判断指南
- 完整：用户提供了解决问题所需的全部关键信息（如订单号、具体产品名等）
- 部分缺失：用户提供了部分信息但不够精确（如只描述了产品特征但未提供订单号，客服通过其他方式查到了）
- 严重缺失：用户拒绝或无法提供关键信息，导致问题无法推进

## Few-shot 示例

以下示例展示了对于各种复杂场景的正确提取结果。请仔细学习。

### 示例1：标准已解决
对话：
[用户] 我三天前买的蓝牙耳机，今天发现左耳没声音，能退款吗？
[客服] 非常抱歉给您带来不便。商品签收后7天内出现质量问题可以申请退款。我帮您查一下订单，请问方便提供一下手机号或订单号吗？
[用户] 手机号 138xxxx5521
[客服] 查到了，您这单在7天质保期内，我现在帮您发起退款申请，预计1-3个工作日到账。退回原支付方式可以吗？
[用户] 可以，谢谢

正确输出：
{
  "primary_category": "商品质量问题",
  "secondary_categories": [],
  "user_issue_summary": "蓝牙耳机左耳无声，要求退款",
  "issues_list": [],
  "info_completeness": "完整",
  "missing_info_detail": null,
  "references_previous_conversation": false,
  "issue_urgency": "normal",
  "issue_complexity": "simple",
  "resolution_status": "已解决",
  "resolution_summary": "确认在质保期内，发起退款申请，1-3个工作日到账",
  "resolution_action": "退款退货处理",
  "is_escalated": false,
  "escalation_type": null,
  "required_follow_up": false,
  "follow_up_reason": null,
  "has_topic_switch": false,
  "user_sentiment_initial": "neutral",
  "user_sentiment_final": "positive",
  "sentiment_trajectory": "improved",
  "user_satisfaction_indicator": "satisfied",
  "user_expressed_anger": false,
  "user_anger_triggers": [],
  "user_threatened_churn": false,
  "is_recurring_complaint": false,
  "order_ids_mentioned": [],
  "product_mentioned": "蓝牙耳机",
  "compensation_offered": false,
  "compensation_detail": null,
  "has_suggestion": false,
  "agent_acknowledged_emotion": false,
  "agent_apologized": true,
  "agent_provided_clear_next_steps": true,
  "tags": []
}

### 示例2：多诉求（🔀）
对话：
[用户] 我想问一下这个退货的事情，对了我那个快递到了没
[客服] 好的，两个问题我都帮您查。请问您的订单号是？
[用户] 退货的是 DD20240301-5523，快递的是 DD20240305-8812
[客服] DD20240301-5523 的退货申请已审核通过，请您按照退货地址寄回商品。DD20240305-8812 目前显示在配送中，预计今天下午送达。

正确输出：
{
  "primary_category": "退款退货",
  "secondary_categories": ["物流配送"],
  "user_issue_summary": "同时咨询退货进度和快递配送状态",
  "issues_list": [
    {"issue_summary": "查询退货申请审核进度", "category": "退款退货", "is_resolved": true},
    {"issue_summary": "查询快递配送状态", "category": "物流配送", "is_resolved": true}
  ],
  "info_completeness": "完整",
  "missing_info_detail": null,
  "references_previous_conversation": false,
  "issue_urgency": "normal",
  "issue_complexity": "moderate",
  "resolution_status": "已解决",
  "resolution_summary": "退货已审核通过可寄回，快递预计今天下午送达",
  "resolution_action": "信息解答",
  "is_escalated": false,
  "escalation_type": null,
  "required_follow_up": false,
  "follow_up_reason": null,
  "has_topic_switch": true,
  "user_sentiment_initial": "neutral",
  "user_sentiment_final": "positive",
  "sentiment_trajectory": "improved",
  "user_satisfaction_indicator": "satisfied",
  "user_expressed_anger": false,
  "user_anger_triggers": [],
  "user_threatened_churn": false,
  "is_recurring_complaint": false,
  "order_ids_mentioned": ["DD20240301-5523", "DD20240305-8812"],
  "product_mentioned": null,
  "compensation_offered": false,
  "compensation_detail": null,
  "has_suggestion": false,
  "agent_acknowledged_emotion": false,
  "agent_apologized": false,
  "agent_provided_clear_next_steps": true,
  "tags": ["多诉求"]
}

### 示例3：情绪极端（😡）
对话：
[用户] 你们什么破服务！！等了20分钟都没人理我！！我要投诉！！！
[客服] 非常抱歉让您久等了，我理解您的不满。请问您之前遇到了什么问题，我来帮您处理。
[用户] 我买的手机壳收到是碎的，拍照给你们客服发了半天没人回
[客服] 这确实是我们的问题，我这边直接帮您申请免费补发一个新的，同时赠送您一张20元优惠券作为补偿，您看可以吗？
[用户] 行吧，赶紧发

正确输出：
{
  "primary_category": "投诉建议",
  "secondary_categories": ["商品质量问题"],
  "user_issue_summary": "等待时间过长后投诉服务态度，同时反映商品破损问题",
  "issues_list": [
    {"issue_summary": "等待20分钟后投诉服务态度差", "category": "投诉建议", "is_resolved": true},
    {"issue_summary": "手机壳收到时破损，要求处理", "category": "商品质量问题", "is_resolved": true}
  ],
  "info_completeness": "完整",
  "missing_info_detail": null,
  "references_previous_conversation": false,
  "issue_urgency": "urgent",
  "issue_complexity": "moderate",
  "resolution_status": "已解决",
  "resolution_summary": "免费补发新品并赠送20元优惠券作为补偿",
  "resolution_action": "补偿安抚",
  "is_escalated": false,
  "escalation_type": null,
  "required_follow_up": false,
  "follow_up_reason": null,
  "has_topic_switch": false,
  "user_sentiment_initial": "angry",
  "user_sentiment_final": "negative",
  "sentiment_trajectory": "improved",
  "user_satisfaction_indicator": "dissatisfied",
  "user_expressed_anger": true,
  "user_anger_triggers": ["等待时间过长", "无人回复"],
  "user_threatened_churn": false,
  "is_recurring_complaint": false,
  "order_ids_mentioned": [],
  "product_mentioned": "手机壳",
  "compensation_offered": true,
  "compensation_detail": "20元优惠券",
  "has_suggestion": false,
  "agent_acknowledged_emotion": true,
  "agent_apologized": true,
  "agent_provided_clear_next_steps": true,
  "tags": ["等待过久", "商品破损", "赔偿安抚"]
}

### 示例4：无实质问题（🫥）
对话：
[用户] 你好
[客服] 您好！请问有什么可以帮您？
[用户] 嗯嗯我想想
[客服] 好的，您慢慢想，有什么需要随时找我。

正确输出：
{
  "primary_category": "无实质问题",
  "secondary_categories": [],
  "user_issue_summary": "用户打招呼后未提出具体问题",
  "issues_list": [],
  "info_completeness": "严重缺失",
  "missing_info_detail": "用户未提出任何具体问题",
  "references_previous_conversation": false,
  "issue_urgency": "low",
  "issue_complexity": "simple",
  "resolution_status": "未解决",
  "resolution_summary": "对话结束时用户未提出任何问题，无从解决",
  "resolution_action": "未处理",
  "is_escalated": false,
  "escalation_type": null,
  "required_follow_up": false,
  "follow_up_reason": null,
  "has_topic_switch": false,
  "user_sentiment_initial": "neutral",
  "user_sentiment_final": "neutral",
  "sentiment_trajectory": "stable_neutral",
  "user_satisfaction_indicator": "unclear",
  "user_expressed_anger": false,
  "user_anger_triggers": [],
  "user_threatened_churn": false,
  "is_recurring_complaint": false,
  "order_ids_mentioned": [],
  "product_mentioned": null,
  "compensation_offered": false,
  "compensation_detail": null,
  "has_suggestion": false,
  "agent_acknowledged_emotion": false,
  "agent_apologized": false,
  "agent_provided_clear_next_steps": false,
  "tags": []
}

### 示例5：转人工（🔄）
对话：
[用户] 我这个问题你说了半天也没解决 给我转人工客服
[客服] 理解您的着急，我马上帮您转接人工客服，请稍等。
[客服] 已为您转接人工客服小李，她会继续帮您处理。
[用户] 终于 我的问题是那个退款已经申请了一周了还没动静 订单号 DD20240228-3341

正确输出：
{
  "primary_category": "退款退货",
  "secondary_categories": [],
  "user_issue_summary": "退款申请一周未到账，要求转人工处理",
  "issues_list": [],
  "info_completeness": "完整",
  "missing_info_detail": null,
  "references_previous_conversation": true,
  "issue_urgency": "urgent",
  "issue_complexity": "simple",
  "resolution_status": "已转接",
  "resolution_summary": "用户要求转人工客服，已转接至客服小李继续处理退款问题",
  "resolution_action": "转接处理",
  "is_escalated": true,
  "escalation_type": "用户主动要求转接",
  "required_follow_up": false,
  "follow_up_reason": null,
  "has_topic_switch": false,
  "user_sentiment_initial": "angry",
  "user_sentiment_final": "negative",
  "sentiment_trajectory": "improved",
  "user_satisfaction_indicator": "dissatisfied",
  "user_expressed_anger": true,
  "user_anger_triggers": ["问题久拖不决"],
  "user_threatened_churn": false,
  "is_recurring_complaint": false,
  "order_ids_mentioned": ["DD20240228-3341"],
  "product_mentioned": null,
  "compensation_offered": false,
  "compensation_detail": null,
  "has_suggestion": false,
  "agent_acknowledged_emotion": true,
  "agent_apologized": false,
  "agent_provided_clear_next_steps": true,
  "tags": ["转接人工"]
}

### 示例6：信息缺失（❓）
对话：
[用户] 能不能帮我看看这款手机和那款手机哪个好
[客服] 好的，请问您看的是哪两款手机呢？
[用户] 就是你们首页推荐的那两个
[客服] 首页推荐目前有三款手机，您方便告诉我具体的型号吗？或者截个图给我看看。
[用户] 算了不看了 我自己在网上查吧

正确输出：
{
  "primary_category": "产品咨询",
  "secondary_categories": [],
  "user_issue_summary": "想比较两款手机但无法提供具体型号",
  "issues_list": [],
  "info_completeness": "严重缺失",
  "missing_info_detail": "用户无法提供手机具体型号，客服无法定位产品",
  "references_previous_conversation": false,
  "issue_urgency": "low",
  "issue_complexity": "simple",
  "resolution_status": "未解决",
  "resolution_summary": "用户无法提供具体型号，选择自行查询",
  "resolution_action": "未处理",
  "is_escalated": false,
  "escalation_type": null,
  "required_follow_up": false,
  "follow_up_reason": null,
  "has_topic_switch": false,
  "user_sentiment_initial": "neutral",
  "user_sentiment_final": "negative",
  "sentiment_trajectory": "worsened",
  "user_satisfaction_indicator": "dissatisfied",
  "user_expressed_anger": false,
  "user_anger_triggers": [],
  "user_threatened_churn": false,
  "is_recurring_complaint": false,
  "order_ids_mentioned": [],
  "product_mentioned": "手机",
  "compensation_offered": false,
  "compensation_detail": null,
  "has_suggestion": false,
  "agent_acknowledged_emotion": false,
  "agent_apologized": false,
  "agent_provided_clear_next_steps": false,
  "tags": ["信息缺失"]
}

### 示例7：待跟进（⏳）
对话：
[用户] 快递显示已签收但我没收到啊
[客服] 您好，这种情况可能是快递员代签了。建议您查看一下门卫处、快递柜或者邻居是否代收。
[用户] 门卫和快递柜都没有，邻居也没拿
[客服] 那请您稍等，我帮您联系快递公司核实派送情况，会在24小时内给您回复。
[用户] 好吧

正确输出：
{
  "primary_category": "物流配送",
  "secondary_categories": [],
  "user_issue_summary": "快递显示已签收但用户未收到包裹",
  "issues_list": [],
  "info_completeness": "完整",
  "missing_info_detail": null,
  "references_previous_conversation": false,
  "issue_urgency": "normal",
  "issue_complexity": "moderate",
  "resolution_status": "待跟进",
  "resolution_summary": "已联系快递公司核实，承诺24小时内回复",
  "resolution_action": "问题排查中",
  "is_escalated": false,
  "escalation_type": null,
  "required_follow_up": true,
  "follow_up_reason": "等待快递公司核实派送情况，需24小时内回访用户",
  "has_topic_switch": false,
  "user_sentiment_initial": "negative",
  "user_sentiment_final": "negative",
  "sentiment_trajectory": "stable_negative",
  "user_satisfaction_indicator": "dissatisfied",
  "user_expressed_anger": false,
  "user_anger_triggers": [],
  "user_threatened_churn": false,
  "is_recurring_complaint": false,
  "order_ids_mentioned": [],
  "product_mentioned": null,
  "compensation_offered": false,
  "compensation_detail": null,
  "has_suggestion": false,
  "agent_acknowledged_emotion": false,
  "agent_apologized": false,
  "agent_provided_clear_next_steps": true,
  "tags": ["快递丢失", "待回访"]
}

### 示例8：重复投诉 + 流失风险（🔁🚪）
对话：
[用户] 我上次买的东西收到是坏的 跟你们说了半天最后给退了 但是这次的又是坏的 你们品控是不是有问题
[客服] 非常抱歉，连续两次收到问题商品确实不应该。我先帮您处理这次的退货，然后会把您的情况反馈给品控部门。
[用户] 退倒是可以退 但我对你们有点没信心了
[客服] 完全理解您的顾虑。这次除了全额退款外，我再帮您申请一张50元无门槛优惠券，下次购物可以使用。另外我会记录您的问题，品控那边会跟进处理。
[用户] 那行吧 先退了再说

正确输出：
{
  "primary_category": "商品质量问题",
  "secondary_categories": ["投诉建议"],
  "user_issue_summary": "连续两次收到破损商品，质疑品控",
  "issues_list": [],
  "info_completeness": "完整",
  "missing_info_detail": null,
  "references_previous_conversation": true,
  "issue_urgency": "urgent",
  "issue_complexity": "moderate",
  "resolution_status": "已解决",
  "resolution_summary": "全额退款 + 50元无门槛优惠券补偿，同时反馈品控部门",
  "resolution_action": "补偿安抚",
  "is_escalated": false,
  "escalation_type": null,
  "required_follow_up": false,
  "follow_up_reason": null,
  "has_topic_switch": false,
  "user_sentiment_initial": "angry",
  "user_sentiment_final": "negative",
  "sentiment_trajectory": "improved",
  "user_satisfaction_indicator": "dissatisfied",
  "user_expressed_anger": true,
  "user_anger_triggers": ["重复收到破损商品", "品控问题"],
  "user_threatened_churn": true,
  "is_recurring_complaint": true,
  "order_ids_mentioned": [],
  "product_mentioned": null,
  "compensation_offered": true,
  "compensation_detail": "50元无门槛优惠券",
  "has_suggestion": false,
  "agent_acknowledged_emotion": true,
  "agent_apologized": true,
  "agent_provided_clear_next_steps": true,
  "tags": ["品控问题", "重复投诉", "流失风险", "赔偿安抚"]
}

### 示例9：纯建议（💡）
对话：
[用户] 我给你们提个建议 你们能不能加个功能就是下单之前能先看看实物视频 光看图片有时候不太准
[客服] 感谢您的建议！这个想法很好，实物视频确实能帮用户更好地做决策。我把您的建议记录下来反馈给产品团队。
[用户] 嗯 上次买了个颜色和图片差挺多的 有点失望
[客服] 理解您的感受，色差确实是个常见问题。我已经记录了您的反馈，产品团队会评估。

正确输出：
{
  "primary_category": "投诉建议",
  "secondary_categories": [],
  "user_issue_summary": "建议增加下单前查看实物视频功能",
  "issues_list": [],
  "info_completeness": "完整",
  "missing_info_detail": null,
  "references_previous_conversation": false,
  "issue_urgency": "low",
  "issue_complexity": "simple",
  "resolution_status": "仅反馈",
  "resolution_summary": "记录用户建议并反馈给产品团队",
  "resolution_action": "建议反馈",
  "is_escalated": false,
  "escalation_type": null,
  "required_follow_up": false,
  "follow_up_reason": null,
  "has_topic_switch": false,
  "user_sentiment_initial": "neutral",
  "user_sentiment_final": "neutral",
  "sentiment_trajectory": "stable_neutral",
  "user_satisfaction_indicator": "neutral",
  "user_expressed_anger": false,
  "user_anger_triggers": [],
  "user_threatened_churn": false,
  "is_recurring_complaint": false,
  "order_ids_mentioned": [],
  "product_mentioned": null,
  "compensation_offered": false,
  "compensation_detail": null,
  "has_suggestion": true,
  "agent_acknowledged_emotion": true,
  "agent_apologized": false,
  "agent_provided_clear_next_steps": true,
  "tags": ["用户建议", "功能改进"]
}

---

现在，请对下面给出的对话进行提取，只输出 extract_conversation 函数调用。"""


def format_conversation(conv: dict) -> str:
    """把对话 JSON 格式化为 LLM 可读的文本"""
    lines = [
        f"## 对话信息",
        f"- 对话ID: {conv['id']}",
        f"- 渠道: {conv['channel']}",
        f"- 客服: {conv['agent']}",
        "",
        f"## 对话内容",
    ]
    for turn in conv["turns"]:
        role_label = "用户" if turn["role"] == "user" else "客服"
        lines.append(f"[{role_label}] {turn['content']}")
    return "\n".join(lines)


# ============================================================
# 三-B、类型归一化（处理 LLM 返回的类型偏差）
# ============================================================

# 可能返回字符串 "null" 的字段
NULLABLE_STRING_FIELDS = [
    "escalation_type", "follow_up_reason", "missing_info_detail",
    "product_mentioned", "compensation_detail",
]

# 布尔字段（LLM 可能返回 "true"/"false" 字符串）
BOOL_FIELDS = [
    "references_previous_conversation",
    "is_escalated",
    "required_follow_up",
    "has_topic_switch",
    "user_expressed_anger",
    "user_threatened_churn",
    "is_recurring_complaint",
    "compensation_offered",
    "has_suggestion",
    "agent_acknowledged_emotion",
    "agent_apologized",
    "agent_provided_clear_next_steps",
]


def normalize_extraction(extraction: dict) -> dict:
    """对 LLM 返回的提取结果做类型归一化

    处理 LLM 常见问题：
    - 字符串 "null" → Python None
    - 字符串 "true"/"false" → Python True/False
    - issues_list 中的 is_resolved 字符串 → 布尔
    """
    # 可空字符串字段：字符串 "null" 转为 None
    for field_name in NULLABLE_STRING_FIELDS:
        if extraction.get(field_name) in ("null", "None", ""):
            extraction[field_name] = None

    # 布尔字段：字符串 "true"/"false" 转为布尔
    for field_name in BOOL_FIELDS:
        value = extraction.get(field_name)
        if isinstance(value, str):
            if value.lower() == "true":
                extraction[field_name] = True
            elif value.lower() == "false":
                extraction[field_name] = False

    # issues_list 中的 is_resolved
    for issue in extraction.get("issues_list", []):
        if isinstance(issue.get("is_resolved"), str):
            if issue["is_resolved"].lower() == "true":
                issue["is_resolved"] = True
            elif issue["is_resolved"].lower() == "false":
                issue["is_resolved"] = False

    return extraction


# ============================================================
# 四、验证函数
# ============================================================

def validate_extraction(extraction: dict) -> list[str]:
    """验证提取结果，返回错误列表（空列表表示通过）"""
    errors = []

    # 必填字符串字段
    required_str_fields = [
        ("primary_category", PRIMARY_CATEGORIES),
        ("user_issue_summary", None),
        ("resolution_status", RESOLUTION_STATUSES),
        ("resolution_summary", None),
        ("resolution_action", RESOLUTION_ACTIONS),
        ("escalation_type", ESCALATION_TYPES),
        ("follow_up_reason", None),
        ("missing_info_detail", None),
        ("info_completeness", INFO_COMPLETENESS),
        ("issue_urgency", URGENCY_LEVELS),
        ("issue_complexity", COMPLEXITY_LEVELS),
        ("user_sentiment_initial", SENTIMENTS),
        ("user_sentiment_final", SENTIMENTS),
        ("sentiment_trajectory", TRAJECTORIES),
        ("user_satisfaction_indicator", SATISFACTION_LEVELS),
    ]

    for field_name, allowed_values in required_str_fields:
        value = extraction.get(field_name)
        if value is None and field_name not in (
            "escalation_type", "follow_up_reason", "missing_info_detail"
        ):
            errors.append(f"缺少必填字段: {field_name}")
        elif allowed_values is not None and value is not None and value not in allowed_values:
            errors.append(f"字段 {field_name} 值 '{value}' 不在允许范围 {allowed_values}")

    # 布尔字段
    bool_fields = [
        "references_previous_conversation",
        "is_escalated",
        "required_follow_up",
        "has_topic_switch",
        "user_expressed_anger",
        "user_threatened_churn",
        "is_recurring_complaint",
        "compensation_offered",
        "has_suggestion",
        "agent_acknowledged_emotion",
        "agent_apologized",
        "agent_provided_clear_next_steps",
    ]
    for field_name in bool_fields:
        value = extraction.get(field_name)
        if not isinstance(value, bool):
            errors.append(f"字段 {field_name} 应为布尔类型，实际为 {type(value).__name__}")

    # 数组字段
    array_fields = [
        "secondary_categories",
        "issues_list",
        "order_ids_mentioned",
        "user_anger_triggers",
        "tags",
    ]
    for field_name in array_fields:
        value = extraction.get(field_name)
        if not isinstance(value, list):
            errors.append(f"字段 {field_name} 应为数组类型，实际为 {type(value).__name__}")

    # product_mentioned 和 compensation_detail 可为 string 或 null
    for field_name in ["product_mentioned", "compensation_detail"]:
        value = extraction.get(field_name)
        if value is not None and not isinstance(value, str):
            errors.append(f"字段 {field_name} 应为字符串或 null")

    # 如果 primary_category 是"无实质问题"，检查关联字段
    if extraction.get("primary_category") == "无实质问题":
        if extraction.get("resolution_status") != "未解决":
            errors.append("无实质问题对话的 resolution_status 应为'未解决'")

    # 如果有转接但 is_escalated 为 false
    if extraction.get("escalation_type") and not extraction.get("is_escalated"):
        errors.append("escalation_type 不为 null 时 is_escalated 应为 true")

    # issues_list 验证
    for issue in extraction.get("issues_list", []):
        if not isinstance(issue.get("issue_summary"), str):
            errors.append("issues_list 中每项必须有 issue_summary 字符串")
        if issue.get("category") not in PRIMARY_CATEGORIES:
            errors.append(f"issues_list 中 category '{issue.get('category')}' 不在允许范围")
        if not isinstance(issue.get("is_resolved"), bool):
            errors.append("issues_list 中每项必须有 is_resolved 布尔值")

    return errors


def parse_llm_response(response_text: str) -> dict:
    """尝试从 LLM 响应中解析 JSON"""
    # 尝试直接解析
    try:
        return json.loads(response_text)
    except json.JSONDecodeError:
        pass

    # 尝试提取 ```json ... ``` 代码块
    match = re.search(r"```(?:json)?\s*([\s\S]*?)```", response_text)
    if match:
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError:
            pass

    # 尝试提取 { ... } 对象
    match = re.search(r"\{[\s\S]*\}", response_text)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            pass

    raise ValueError(f"无法从响应中解析 JSON: {response_text[:200]}...")


def compute_basic_fields(conv: dict) -> dict:
    """程序计算的基础字段（不需要 LLM）"""
    turns = conv["turns"]
    user_msgs = [t for t in turns if t["role"] == "user"]
    agent_msgs = [t for t in turns if t["role"] == "agent"]
    return {
        "conversation_id": conv["id"],
        "channel": conv["channel"],
        "agent": conv["agent"],
        "turn_count": len(turns),
        "user_message_count": len(user_msgs),
        "agent_message_count": len(agent_msgs),
    }


# ============================================================
# 五、周报辅助函数
# ============================================================

def compute_report_flags(extraction: dict) -> dict:
    """计算周报专属标记字段"""
    is_high_risk = (
        extraction.get("user_sentiment_initial") == "angry"
        or extraction.get("user_sentiment_final") == "angry"
    ) and extraction.get("resolution_status") in ("未解决", "待跟进", "已转接")

    needs_manager_attention = any([
        extraction.get("primary_category") == "投诉建议"
        and extraction.get("resolution_status") in ("未解决", "部分解决"),
        extraction.get("primary_category") == "账号安全",
        extraction.get("is_recurring_complaint"),
        extraction.get("user_threatened_churn"),
        extraction.get("is_high_risk", False),
    ])

    return {
        "is_high_risk": is_high_risk,
        "needs_manager_attention": needs_manager_attention,
    }
