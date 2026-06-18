"""
客服对话提取脚本
使用 OpenAI SDK + DeepSeek，逐条对话调用 function calling 提取结构化字段
"""

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from openai import OpenAI

from extract_schema import (
    EXTRACTION_JSON_SCHEMA,
    SYSTEM_PROMPT,
    compute_basic_fields,
    compute_report_flags,
    format_conversation,
    normalize_extraction,
    parse_llm_response,
    validate_extraction,
)

# ============================================================
# 配置
# ============================================================

INPUT_FILE = Path(__file__).parent / "task2_conversations.json"
OUTPUT_DIR = Path(__file__).parent / "output"
OUTPUT_FILE = OUTPUT_DIR / f"extractions_{datetime.now().strftime('%Y-%m-%d')}.json"

MODEL = "deepseek-v4-flash"
MAX_RETRIES = 2
DELAY_SECONDS = 0.3  # API 调用间隔


def main():
    # 0. 设置 UTF-8 输出（Windows 兼容）
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    # 1. 检查 API Key
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        print("错误：请设置环境变量 DEEPSEEK_API_KEY")
        sys.exit(1)

    # 2. 加载对话
    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        conversations = json.load(f)
    print(f"已加载 {len(conversations)} 条对话")

    # 3. 初始化客户端
    client = OpenAI(api_key=api_key, base_url="https://api.deepseek.com")

    # 4. 加载已有缓存（断点续传）
    results = []
    processed_ids = set()
    if OUTPUT_FILE.exists():
        with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
            results = json.load(f)
        processed_ids = {r["conversation_id"] for r in results}
        print(f"从缓存恢复 {len(results)} 条已提取结果")

    # 5. 逐条提取
    tools = [{
        "type": "function",
        "function": {
            "name": "extract_conversation",
            "description": "从客服对话中提取结构化信息，用于生成客服主管周报",
            "parameters": EXTRACTION_JSON_SCHEMA,
        },
    }]

    for i, conv in enumerate(conversations):
        conv_id = conv["id"]

        if conv_id in processed_ids:
            print(f"[{i+1}/{len(conversations)}] {conv_id} - 跳过（已缓存）")
            continue

        print(f"[{i+1}/{len(conversations)}] {conv_id} - 提取中...", end=" ", flush=True)

        user_message = format_conversation(conv)
        extraction = None

        for retry in range(MAX_RETRIES + 1):
            try:
                response = client.chat.completions.create(
                    model=MODEL,
                    messages=[
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": user_message},
                    ],
                    tools=tools,
                    temperature=0,
                )

                # 解析 function call 返回的 JSON
                tool_calls = response.choices[0].message.tool_calls
                if tool_calls and tool_calls[0].function.arguments:
                    extraction = json.loads(tool_calls[0].function.arguments)
                else:
                    # 有些模型可能不在 tool_call 中返回，尝试解析 content
                    extraction = parse_llm_response(
                        response.choices[0].message.content or ""
                    )

                if extraction:
                    break

            except json.JSONDecodeError as e:
                print(f"JSON解析失败 (retry {retry+1}): {e}")
                if retry == MAX_RETRIES:
                    print(f"  {conv_id} 在 {MAX_RETRIES} 次重试后仍失败，跳过")
                    extraction = {
                        "primary_category": "无实质问题",
                        "user_issue_summary": "提取失败",
                        "resolution_status": "未解决",
                        "_extraction_error": str(e),
                    }
            except Exception as e:
                print(f"API调用失败 (retry {retry+1}): {e}")
                if retry < MAX_RETRIES:
                    time.sleep(2)
                else:
                    print(f"  {conv_id} 在 {MAX_RETRIES} 次重试后仍失败，跳过")
                    extraction = {
                        "primary_category": "无实质问题",
                        "user_issue_summary": "提取失败",
                        "resolution_status": "未解决",
                        "_extraction_error": str(e),
                    }

        # 6. 归一化类型 + 合并基础字段
        extraction = normalize_extraction(extraction)
        full_result = {**compute_basic_fields(conv), **extraction}

        # 7. 验证
        errors = validate_extraction(extraction)
        if errors:
            print(f"[!] 验证警告: {'; '.join(errors[:3])}")
            full_result["_validation_errors"] = errors

        # 8. 计算周报标记
        full_result.update(compute_report_flags(full_result))

        results.append(full_result)
        processed_ids.add(conv_id)

        # 增量保存
        OUTPUT_DIR.mkdir(exist_ok=True)
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=2)

        print("✓")

        # 频率控制
        time.sleep(DELAY_SECONDS)

    # 9. 最终统计
    success = sum(1 for r in results if not r.get("_extraction_error"))
    with_errors = sum(1 for r in results if r.get("_validation_errors"))
    print(f"\n提取完成: {success}/{len(results)} 成功, {with_errors} 有验证警告")
    print(f"结果已保存到: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
