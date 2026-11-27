#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""提交前自检：确保本机数据和个人信息不会被推到公开仓库。

用法:
    python tools/check_public.py          # 检查已暂存的文件（git commit 时自动跑）
    python tools/check_public.py --all    # 检查当前所有被跟踪的文件

退出码非 0 表示发现问题，提交会被拦下。

私有关键词放在仓库根目录的 `.private-words` 里（每行一个，已被 .gitignore 忽略），
这样你自己的黑名单不会跟着仓库一起公开。
"""

import os
import re
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 允许出现的占位账户名。真实账户名一个都不能进仓库。
ALLOWED_ACCOUNTS = {"demo", "me", "user", "yourname", "your-name", "用户名", "你的用户名"}

# 作者署名本来就在 LICENSE / README 里，这两个文件不做关键词检查
WORD_BYPASS = {"LICENSE", "README.md"}

# 体积上限，超过的多半是扫描结果或截图原始文件
MAX_MB = 3

BINARY_EXT = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp", ".svgz",
              ".zip", ".gz", ".7z", ".exe", ".pdf", ".woff", ".woff2", ".ttf"}


def git(*args):
    out = subprocess.run(["git"] + list(args), cwd=BASE,
                         capture_output=True, text=True, encoding="utf-8")
    return [l for l in out.stdout.splitlines() if l.strip()]


def staged_files():
    return git("diff", "--cached", "--name-only", "--diff-filter=ACMR")


def tracked_files():
    return git("ls-files")


def load_private_words():
    p = os.path.join(BASE, ".private-words")
    if not os.path.exists(p):
        return []
    with open(p, "r", encoding="utf-8") as f:
        return [l.strip() for l in f if l.strip() and not l.startswith("#")]


def check(files):
    issues = []
    words = load_private_words()

    for rel in files:
        rel = rel.strip().strip('"')
        full = os.path.join(BASE, rel)
        if not os.path.isfile(full):
            continue

        # 1. 本地数据目录一律不许入库，只有示例文件例外
        if rel.startswith("data/") and rel != "data/advice.sample.json":
            issues.append((rel, "这是本机数据，不该进仓库"))

        # 2. 敏感目录
        for bad in (".workbuddy/", "__pycache__/", ".venv/"):
            if rel.startswith(bad):
                issues.append((rel, "不应入库的目录"))

        # 3. 体积
        size = os.path.getsize(full)
        if size > MAX_MB * 1024 * 1024:
            issues.append((rel, "文件过大 %.1f MB，确认是否应该提交" % (size / 1048576)))

        ext = os.path.splitext(rel)[1].lower()
        if ext in BINARY_EXT:
            continue

        # 4. 文本扫描
        try:
            with open(full, "r", encoding="utf-8", errors="ignore") as f:
                text = f.read()
        except OSError:
            continue

        for m in re.finditer(r"[A-Za-z]:[\\/]+Users[\\/]+([A-Za-z0-9_.\-]+)", text):
            acct = m.group(1).lower()
            if acct not in ALLOWED_ACCOUNTS:
                line = text[:m.start()].count("\n") + 1
                issues.append((rel, "第 %d 行出现真实账户路径 C:\\Users\\%s" % (line, m.group(1))))

        if words and os.path.basename(rel) not in WORD_BYPASS:
            for w in words:
                if w in text:
                    line = text[:text.index(w)].count("\n") + 1
                    issues.append((rel, "第 %d 行含有私有关键词「%s」" % (line, w)))
    return issues


def main():
    files = tracked_files() if "--all" in sys.argv else staged_files()
    if not files:
        print("没有需要检查的文件。")
        return 0

    issues = check(files)
    if not issues:
        print("检查通过：%d 个文件，没发现本机数据或个人信息。" % len(files))
        return 0

    print("\n发现问题，已阻止提交：\n")
    seen = set()
    for rel, why in issues:
        if (rel, why) in seen:
            continue
        seen.add((rel, why))
        print("  %s\n      %s" % (rel, why))
    print("\n确认无误的话：从暂存区移出  git restore --staged <文件>")
    print("若确实要提交该文件，加 --no-verify 跳过钩子。\n")
    return 1


if __name__ == "__main__":
    sys.exit(main())
