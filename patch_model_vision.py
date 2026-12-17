#!/usr/bin/env python3
# 為 LiteLLM config.yaml 的多模態具名模型補上 model_info.supports_vision: true。
# 背景：Cline（VS Code 擴充）以 /model/info 回應的 model_info.supports_vision 判定圖片能力，
#       未設定時 UI 顯示 Images: No 並禁止附圖；閘道端本身收圖正常（2026-12-14 以 64x64 PNG 實測）。
# 範圍：補 glm-5.3-flash、gemini-4-hydrogen、deepseek-v4.1-flash-1214 與 1017；
#       z-ai/glm-5.3 為純文字模型（直連 OpenRouter 亦不受理圖片），
#       claude-sonnet-5.5 由 LiteLLM 內建對照表回報 true，皆不列入。
#       2026-12-17：deepseek 1214／1017 在 OpenRouter 標示 text+image->text 且實測可收圖（回應 Red），補列。
# 用法：
#   sudo python3 patch_model_vision.py --dry-run   # 只預覽差異，api_key 已遮罩
#   sudo python3 patch_model_vision.py             # 寫入，並自動備份成 config.yaml.bak.<timestamp>
#   python3 patch_model_vision.py --config <路徑> --dry-run   # 對指定檔案預覽（測試用）
import re
import shutil
import sys
import time

CONFIG = "/opt/litellm-proxy/config.yaml"
VISION_MODELS = (
    "z-ai/glm-5.3-flash",
    "google/gemini-4-hydrogen",
    "deepseek/deepseek-v4.1-flash-1214",
    "deepseek/deepseek-v4.1-flash-1017",
)
MODEL_INFO_LINE = "    model_info:"
VISION_LINE = "      supports_vision: true"


SECRET_RE = re.compile(
    r'(?i)((?:api_key|master_key|database_url|password|secret|token)\s*:\s*"?)[^\s"]+'
)


def mask(line):
    return SECRET_RE.sub(r"\1***MASKED***", line)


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


def patch(lines, model, dry_run):
    marks = []
    start, end = block_bounds(lines, model)
    if start is None:
        print("SKIP（找不到模型區塊）:", model)
        return lines, False, marks

    block = lines[start:end]
    if any(line.strip().startswith("supports_vision:") for line in block):
        print("  已存在 supports_vision 設定，略過:", model)
        return lines, False, marks

    info_pos = None
    for idx in range(start, end):
        if lines[idx].rstrip() == MODEL_INFO_LINE:
            info_pos = idx
            break

    if info_pos is not None:
        if dry_run:
            print("  + 插入(model_info 內):", VISION_LINE.strip())
        lines.insert(info_pos + 1, VISION_LINE)
        marks.append(info_pos + 1)
        return lines, True, marks

    # 沒有 model_info 區塊：插在區塊最後一個「非空白且非註解」行之後
    # （區塊尾端常接著下一筆的說明註解，插在註解後面會讓縮排語意混淆）
    insert_at = end
    for idx in range(end - 1, start, -1):
        stripped = lines[idx].strip()
        if stripped and not stripped.startswith("#"):
            insert_at = idx + 1
            break
    new_lines = [MODEL_INFO_LINE, VISION_LINE]
    if dry_run:
        for line in new_lines:
            print("  + 插入:", line.strip())
    for offset, line in enumerate(new_lines):
        lines.insert(insert_at + offset, line)
    marks.extend(range(insert_at, insert_at + len(new_lines)))
    return lines, True, marks


def parse_argv(argv):
    dry_run = "--dry-run" in argv
    config = CONFIG
    if "--config" in argv:
        pos = argv.index("--config")
        if pos + 1 >= len(argv):
            raise SystemExit("錯誤：--config 需要一個檔案路徑")
        config = argv[pos + 1]
    return dry_run, config


def main() -> int:
    dry_run, config = parse_argv(sys.argv[1:])
    print("模式:", "DRY-RUN（不寫檔）" if dry_run else "寫入")
    print("目標檔:", config)

    with open(config, "r", encoding="utf-8") as fh:
        lines = fh.read().splitlines()

    changed_any = False
    marks = []
    for model in VISION_MODELS:
        print("\n=== %s ===" % model)
        lines, changed, inserted = patch(lines, model, dry_run)
        changed_any = changed_any or changed
        marks.extend(inserted)

    if not changed_any:
        print("\n沒有任何變更。")
        return 0

    if dry_run:
        # 只印出插入位置與上下各 4 行，避免把整份設定（含機密欄位）輸出到終端
        print("\n--- 插入區段預覽（機密欄位已遮罩）---")
        shown = set()
        for mark in marks:
            lo = max(0, mark - 4)
            hi = min(len(lines), mark + 5)
            if any(pos in shown for pos in range(lo, hi)):
                continue
            shown.update(range(lo, hi))
            for pos in range(lo, hi):
                print("%s%4d | %s" % ("+ " if pos in marks else "  ", pos + 1, mask(lines[pos])))
            print("  ...")
        return 0

    backup = "%s.bak.%s" % (config, time.strftime("%Y%m%d%H%M%S"))
    shutil.copy2(config, backup)
    with open(config, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n已備份:", backup)
    print("已寫入:", config)
    print("套用後執行: docker restart litellm-proxy")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
