#!/usr/bin/env python3
# 為 Cline（VS Code 擴充）的 LiteLLM 模型資訊補上舊版布林旗標，讓 UI 的 Images 欄位正確顯示 Yes。
# 背景：擴充 4.1.28 解析 GET /v1/model/info 後，只用 capabilities 陣列表達能力
#       （qpe(r,"images",!!e.supportsImages)），但 webview 的「Advanced → Images」與模型徽章
#       仍讀取 modelInfo.supportsImages（webview 內為 YBn=e=>!!e.supportsImages、fQn 同上）。
#       因此即使閘道對 glm 回報 supports_vision: true，只要該筆資訊少了 supportsImages，
#       下拉選單與詳情一律顯示 Images: No。
# 作法：在 T7t 的回傳物件中一併帶上三個布林旗標，資料來源與 capabilities 的判斷完全相同。
# 影響範圍：只動擴充的 dist/extension.js；擴充更新會產生新版本目錄，需重跑本腳本。
# 用法：
#   python patch_cline_vision_flag.py --dry-run
#   python patch_cline_vision_flag.py
#   python patch_cline_vision_flag.py --path <extension.js 路徑>   # 只處理指定檔案（測試用）
# 未給 --path 時會自動掃描桌面版 VS Code、code-server、Remote-SSH/WSL 三處安裝目錄。
import glob
import os
import re
import shutil
import subprocess
import sys
import time

ANCHOR = (
    'let r=["streaming","tools"];'
    'return qpe(r,"images",!!e.supportsImages),'
    'qpe(r,"prompt-cache",!!e.supportsPromptCache),'
    'qpe(r,"reasoning",!!e.supportsReasoning),'
    '{id:t,name:e.name??t,contextWindow:e.contextWindow,maxInputTokens:e.maxInputTokens,'
    'maxTokens:e.maxTokens,capabilities:r,releaseDate:e.releaseDate,status:"active"}'
)
PATCHED = (
    'let r=["streaming","tools"];'
    'return qpe(r,"images",!!e.supportsImages),'
    'qpe(r,"prompt-cache",!!e.supportsPromptCache),'
    'qpe(r,"reasoning",!!e.supportsReasoning),'
    '{id:t,name:e.name??t,contextWindow:e.contextWindow,maxInputTokens:e.maxInputTokens,'
    'maxTokens:e.maxTokens,supportsImages:!!e.supportsImages,'
    'supportsPromptCache:!!e.supportsPromptCache,'
    'supportsReasoning:!!e.supportsReasoning,'
    'capabilities:r,releaseDate:e.releaseDate,status:"active"}'
)
EXT_ROOT_DIRS = (
    os.path.join(os.path.expanduser("~"), ".vscode", "extensions"),
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "code-server", "Data", "extensions"),
    os.path.join(os.path.expanduser("~"), ".vscode-server", "extensions"),
)


def version_key(path):
    match = re.search(r"claude-dev-(\d+)\.(\d+)\.(\d+)", path)
    return tuple(int(x) for x in match.groups()) if match else (0, 0, 0)


def find_extensions(explicit):
    if explicit:
        return [explicit]
    found = []
    for root in EXT_ROOT_DIRS:
        if not root:
            continue
        pattern = os.path.join(root, "saoudrizwan.claude-dev-*", "dist", "extension.js")
        found.extend(p for p in glob.glob(pattern) if os.path.isfile(p))
    return sorted(set(found), key=version_key)


def node_check(path):
    if not shutil.which("node"):
        return False, False, "找不到 node，略過語法檢查"
    proc = subprocess.run(["node", "--check", path], capture_output=True, text=True)
    message = (proc.stderr or proc.stdout or "").strip()
    return True, proc.returncode == 0, message[:400]


def patch_one(path, dry_run):
    print("\n=== %s ===" % path)
    print("檔案大小:", os.path.getsize(path), "bytes")

    with open(path, "r", encoding="utf-8", errors="surrogateescape") as fh:
        text = fh.read()

    if PATCHED in text:
        print("已套用視覺旗標修補，無須變更。")
        return True

    hits = text.count(ANCHOR)
    print("命中錨點次數:", hits)
    if hits != 1:
        print("錨點比對失敗（擴充版本可能已改寫此段），跳過此檔。")
        return False

    patched_text = text.replace(ANCHOR, PATCHED, 1)
    index = patched_text.find(PATCHED)
    print("\n--- 套用後片段 ---")
    print(patched_text[max(0, index - 200):index + len(PATCHED) + 40])

    baseline_ok = False
    available, ok, message = node_check(path)
    if available:
        baseline_ok = ok
        print("\n原檔語法檢查:", "通過" if ok else "失敗（將於寫入後再驗證）")
        if not ok and message:
            print(message)

    if dry_run:
        print("DRY-RUN：未寫入此檔。")
        return True

    backup = "%s.bak.%s" % (path, time.strftime("%Y%m%d%H%M%S"))
    shutil.copy2(path, backup)
    with open(path, "w", encoding="utf-8", errors="surrogateescape") as fh:
        fh.write(patched_text)
    print("已備份:", backup)
    print("已寫入:", path)

    if baseline_ok:
        available, ok, message = node_check(path)
        if not ok:
            shutil.copy2(backup, path)
            print("套用後語法檢查失敗，已自動還原原檔。")
            if message:
                print(message)
            return False
        print("套用後語法檢查: 通過")
    return True


def main() -> int:
    argv = sys.argv[1:]
    dry_run = "--dry-run" in argv
    explicit = None
    if "--path" in argv:
        pos = argv.index("--path")
        if pos + 1 >= len(argv):
            raise SystemExit("錯誤：--path 需要一個檔案路徑")
        explicit = argv[pos + 1]

    paths = find_extensions(explicit)
    if not paths:
        print("找不到 Cline 擴充的 dist/extension.js，請確認已安裝 saoudrizwan.claude-dev。")
        return 1

    print("模式:", "DRY-RUN（不寫檔）" if dry_run else "寫入")
    print("找到 %d 個安裝位置" % len(paths))
    ok_all = True
    for path in paths:
        if not patch_one(path, dry_run):
            ok_all = False

    if not dry_run:
        print(
            "\n桌面版請執行「Developer: Reload Window」；"
            "code-server 請於瀏覽器分頁重新載入視窗，"
            "重新載入後在 UI 重新選一次模型，Images 才會依新資訊更新。"
        )
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
