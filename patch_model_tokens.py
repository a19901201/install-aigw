#!/usr/bin/env python3
# 為 litellm config.yaml 的所有對話模型補上 /model/info 的上下文長度欄位：
#   model_info.max_input_tokens: 200000
#   model_info.max_output_tokens: 65536
# 既有 model_info 區塊（例如 supports_vision）會保留，只補缺的鍵或更新既有值。
# embedding 模型（baai/bge-m3）不列入。
# 先用 --dry-run 預覽，正式寫入時自動備份 config.yaml.bak.<timestamp>。
import re
import shutil
import sys
import time

CONFIG = "/opt/litellm-proxy/config.yaml"

MODELS = [
    "z-ai/glm-5.3",
    "z-ai/glm-5.3-flash",
    "deepseek/deepseek-v4.1-flash-1214",
    "deepseek/deepseek-v4.1-flash-1017",
    "google/gemini-4-hydrogen",
    "anthropic/claude-sonnet-5.5",
]

FIELDS = [
    ("max_input_tokens", 200000),
    ("max_output_tokens", 65536),
]


def block_bounds(lines, model):
    """回傳 (起始行, 結束行[不含])；找不到回傳 (None, None)。"""
    start = None
    needle = '- model_name: "%s"' % model
    for idx, line in enumerate(lines):
        if line.strip() == needle:
            start = idx
            break
    if start is None:
        return None, None
    end = len(lines)
    for idx in range(start + 1, len(lines)):
        stripped = lines[idx]
        if stripped.startswith("  - model_name:") or stripped.startswith("general_settings:"):
            end = idx
            break
    return start, end


def model_info_bounds(lines, start, end):
    """回傳 model_info 區塊 (標頭行, 結束行[不含])；不存在回傳 (None, None)。"""
    head = None
    for idx in range(start, end):
        if lines[idx].rstrip() == "    model_info:":
            head = idx
            break
    if head is None:
        return None, None
    stop = end
    for idx in range(head + 1, end):
        line = lines[idx]
        if line.strip() and not line.startswith("      "):
            stop = idx
            break
    # 排除尾端空行
    while stop > head + 1 and not lines[stop - 1].strip():
        stop -= 1
    return head, stop


def patch_block(lines, model, dry_run):
    start, end = block_bounds(lines, model)
    if start is None:
        print("  ! 找不到模型區塊（略過）:", model)
        return lines, False

    head, stop = model_info_bounds(lines, start, end)

    if head is None:
        # 沒有 model_info：插在區塊最後一行內容之後（略過尾端空行與下一模型的註解）
        last = end - 1
        while last > start and (
            not lines[last].strip() or lines[last].strip().startswith("#")
        ):
            last -= 1
        insert_at = last + 1
        new_lines = ["    model_info:"] + [
            "      %s: %d" % (name, value) for name, value in FIELDS
        ]
        if dry_run:
            for line in new_lines:
                print("  + 插入: %s" % line.strip())
        for offset, line in enumerate(new_lines):
            lines.insert(insert_at + offset, line)
        return lines, True

    # 已有 model_info：逐鍵比對，缺的依 FIELDS 順序接在既有欄位之後
    changed = False
    insert_at = stop
    for name, value in FIELDS:
        pattern = re.compile(r"^      %s:\s*(\S+)\s*$" % name)
        found = None
        for idx in range(head + 1, stop):
            if pattern.match(lines[idx]):
                found = idx
                break
        desired = "      %s: %d" % (name, value)
        if found is None:
            if dry_run:
                print("  + 插入: %s" % desired.strip())
            lines.insert(insert_at, desired)
            stop += 1
            insert_at += 1
            changed = True
        elif lines[found] != desired:
            if dry_run:
                print("  ~ 更新: %s -> %s" % (lines[found].strip(), desired.strip()))
            lines[found] = desired
            changed = True

    if not changed:
        print("  = 已符合（略過）:", model)
    return lines, changed



def mask(line):
    return re.sub(r'(api_key:\s*")[^"]+', r"\1***MASKED***", line)


def main() -> int:
    dry_run = "--dry-run" in sys.argv
    with open(CONFIG, "r", encoding="utf-8") as fh:
        lines = fh.read().splitlines()

    print("模式:", "DRY-RUN（不寫檔）" if dry_run else "寫入")
    changed_any = False
    for model in MODELS:
        print("\n=== %s ===" % model)
        lines, changed = patch_block(lines, model, dry_run)
        changed_any = changed_any or changed

    if not changed_any:
        print("\n沒有任何變更。")
        return 0

    if dry_run:
        print("\n--- 變更後 model_list 預覽（api_key 已遮罩）---")
        for line in lines:
            if line.startswith("general_settings:"):
                break
            print(mask(line))
        return 0

    backup = "%s.bak.%s" % (CONFIG, time.strftime("%Y%m%d%H%M%S"))
    shutil.copy2(CONFIG, backup)
    with open(CONFIG, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n已備份:", backup)
    print("已寫入:", CONFIG)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
