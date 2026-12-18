#!/usr/bin/env python3
# 為 Cline（VS Code 擴充）的 LiteLLM 模型清單加上去重邏輯，移除「前綴別名」造成的重複模型。
# 背景：Cline 的 LiteLLM 提供者（dist/extension.js 的 Gmn.litellm）解析 GET /v1/model/info 時，
#       會同時以 model_name 與 litellm_params.model 兩個鍵建立索引：
#         d[h]=w, p&&(d[p]={...w,id:p,name:p})
#       於是 `deepseek/deepseek-v4.1-flash-1214`（model_name）與
#       `openrouter/deepseek/deepseek-v4.1-flash-1214`（litellm_params.model）會並列在下拉選單，
#       後者閘道未登錄，選了必定回 `Invalid model name`。
# 作法：在組完索引後刪除「去掉第一段前綴後仍有同名項目」的鍵，只留下 model_name 版本。
# 影響範圍：只動這一支擴充的 dist/extension.js；擴充更新會產生新版本目錄，需重跑本腳本。
# 錨點相容性：Cline 4.1.28 為 `w` 版寫法，4.1.30 起改為 `x` 版寫法（並加上 .trim()），
#             兩版皆支援，實際套用哪一版由檔案內容自動判斷。
# 用法：
#   python patch_cline_model_list.py --dry-run
#   python patch_cline_model_list.py
#   python patch_cline_model_list.py --path <extension.js 路徑>   # 只處理指定檔案（測試用）
# 未給 --path 時會自動掃描桌面版 VS Code、code-server、Remote-SSH/WSL 三處安裝目錄。
import glob
import os
import re
import shutil
import subprocess
import sys
import time

DEDUP_SNIPPET = 'for(let k of Object.keys(d)){let q=k.indexOf("/");q>0&&d[k.slice(q+1)]&&delete d[k]}'
# (錨點, 套用後片段)；錨點皆為組完索引準備 return 的原始寫法。
VARIANTS = (
    (
        'd[h]=w,p&&(d[p]={...w,id:p,name:p})}return d}',
        'd[h]=w,p&&(d[p]={...w,id:p,name:p})}' + DEDUP_SNIPPET + 'return d}',
    ),
    (
        'd[h]=x,p&&(d[p]={...x,id:p,name:p})}return d}',
        'd[h]=x,p&&(d[p]={...x,id:p,name:p})}' + DEDUP_SNIPPET + 'return d}',
    ),
)
# 三種可能的安裝位置：桌面版 VS Code、code-server、Remote-SSH/WSL。
# 只改桌面版目錄不會影響 code-server 開啟的視窗，因此全部掃描、逐一處理。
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
    """回傳 (可用, 通過, 訊息)；node 不存在時視為不可用。"""
    if not shutil.which("node"):
        return False, False, "找不到 node，略過語法檢查"
    proc = subprocess.run(["node", "--check", path], capture_output=True, text=True)
    message = (proc.stderr or proc.stdout or "").strip()
    return True, proc.returncode == 0, message[:400]


def patch_one(path, dry_run):
    """回傳 True 表示成功（含原本已套用）；False 表示失敗。"""
    print("\n=== %s ===" % path)
    print("檔案大小:", os.path.getsize(path), "bytes")

    with open(path, "r", encoding="utf-8", errors="surrogateescape") as fh:
        text = fh.read()

    if DEDUP_SNIPPET in text:
        print("已套用去重邏輯，無須變更。")
        return True

    matched = None
    for anchor, patched in VARIANTS:
        hits = text.count(anchor)
        print("命中錨點次數(%s):" % anchor[:24], hits)
        if hits == 1:
            matched = (anchor, patched)
    if matched is None:
        print("錨點比對失敗（擴充版本可能已改寫此段），跳過此檔。")
        return False

    anchor, patched = matched
    patched_text = text.replace(anchor, patched, 1)
    PATCHED = patched
    index = patched_text.find(PATCHED)
    print("\n--- 套用後片段 ---")
    print(patched_text[max(0, index - 260):index + len(PATCHED) + 60])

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
            "擴充才會重新載入。"
        )
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
