#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成演示数据 data/scan_DEMO.json

用途有两个：
1. 别人 clone 下来，不扫自己的盘也能先看看界面长什么样；
2. 写文档、做截图时用这套虚构数据，避免暴露真实目录名。

    python tools/make_demo.py
"""

import json
import os
import time

GB = 1024 ** 3
MB = 1024 ** 2
SEP = "\\"
ROOT = "C:\\"
MTIME = 1764050000

SAFE, CAUTION, LOCKED, UNKNOWN = 0, 1, 2, 3

# 结构：[名称, 大小(可省略), 风险, 是否折叠, 子项]
# 省略大小的目录会由子项累加得出。
TREE = [
    ["Windows", None, LOCKED, False, [
        ["System32", 11.4 * GB, LOCKED, True, []],
        ["WinSxS", 9.6 * GB, LOCKED, True, []],
        ["SysWOW64", 3.1 * GB, LOCKED, True, []],
        ["assembly", 2.4 * GB, LOCKED, True, []],
        ["Installer", 1.9 * GB, LOCKED, True, []],
    ]],
    ["Program Files", None, LOCKED, False, [
        ["Microsoft Office", 6.2 * GB, LOCKED, True, []],
        ["NVIDIA Corporation", 4.1 * GB, LOCKED, True, []],
        ["Docker", 3.4 * GB, LOCKED, True, []],
        ["common files", 2.8 * GB, LOCKED, True, []],
        ["Git", 1.2 * GB, LOCKED, True, []],
        ["Microsoft VS Code", 1.1 * GB, LOCKED, True, []],
        ["Python311", 0.9 * GB, LOCKED, True, []],
        ["7-Zip", 0.05 * GB, LOCKED, True, []],
    ]],
    ["Program Files (x86)", None, LOCKED, False, [
        ["Steam", 4.2 * GB, LOCKED, True, []],
        ["Microsoft", 3.1 * GB, LOCKED, True, []],
        ["Adobe", 1.9 * GB, LOCKED, True, []],
    ]],
    ["ProgramData", 6.4 * GB, UNKNOWN, False, [
        ["Microsoft", 3.1 * GB, UNKNOWN, True, []],
        ["NVIDIA Corporation", 2.2 * GB, UNKNOWN, False, [
            ["Downloader", 1.4 * GB, CAUTION, True, []],
            ["Installer2", 0.6 * GB, UNKNOWN, True, []],
        ]],
    ]],
    ["Users", None, UNKNOWN, False, [
        ["demo", None, UNKNOWN, False, [
            ["AppData", None, UNKNOWN, False, [
                ["Local", None, UNKNOWN, False, [
                    ["Temp", 3.4 * GB, SAFE, True, []],
                    ["npm-cache", 2.1 * GB, SAFE, True, []],
                    ["pip", 1.2 * GB, SAFE, True, []],
                    ["NVIDIA", 1.8 * GB, SAFE, True, []],
                    ["Microsoft", None, UNKNOWN, False, [
                        ["Edge", 1.6 * GB, SAFE, True, []],
                        ["Teams", 0.9 * GB, CAUTION, True, []],
                    ]],
                    ["Google", 2.3 * GB, SAFE, True, []],
                    ["Programs", None, UNKNOWN, False, [
                        ["Microsoft VS Code", 1.1 * GB, LOCKED, True, []],
                        ["Docker", 0.8 * GB, LOCKED, True, []],
                    ]],
                ]],
                ["Roaming", None, CAUTION, False, [
                    ["Code", 4.2 * GB, CAUTION, True, []],
                    ["Slack", 1.1 * GB, CAUTION, True, []],
                    ["WeChat", 3.6 * GB, CAUTION, True, []],
                    ["npm-cache", 0.4 * GB, SAFE, True, []],
                ]],
            ]],
            ["Downloads", None, CAUTION, False, [
                ["ubuntu-24.04.2-desktop-amd64.iso", 5.4 * GB, CAUTION, False, []],
                ["node-v22.11.0-x64.msi", 0.03 * GB, CAUTION, False, []],
                ["dataset-images.tar.gz", 8.6 * GB, CAUTION, False, []],
                ["design-assets.zip", 2.3 * GB, CAUTION, False, []],
                ["model-weights.bin", 12.4 * GB, CAUTION, False, []],
                ["screenshots", 0.9 * GB, UNKNOWN, True, []],
                ["旧项目备份", 6.2 * GB, CAUTION, True, []],
            ]],
            ["Documents", None, CAUTION, False, [
                ["课程资料", 3.4 * GB, UNKNOWN, False, [
                    ["机器学习", 1.6 * GB, UNKNOWN, True, []],
                    ["数据库原理", 0.8 * GB, UNKNOWN, True, []],
                    ["人工智能导论", 1.0 * GB, UNKNOWN, True, []],
                ]],
                ["论文", 2.1 * GB, UNKNOWN, True, []],
                ["Office 缓存", 1.4 * GB, CAUTION, True, []],
            ]],
            ["Videos", 18.7 * GB, CAUTION, True, []],
            ["Pictures", 6.1 * GB, CAUTION, True, []],
            ["Desktop", 1.2 * GB, CAUTION, True, []],
            ["projects", None, UNKNOWN, False, [
                ["web-shop", None, UNKNOWN, False, [
                    ["node_modules", 1.8 * GB, SAFE, True, []],
                    ["src", 0.02 * GB, UNKNOWN, False, []],
                    [".git", 0.4 * GB, CAUTION, True, []],
                ]],
                ["api-server", None, UNKNOWN, False, [
                    [".venv", 0.9 * GB, SAFE, True, []],
                    ["app", 0.01 * GB, UNKNOWN, False, []],
                ]],
                ["ml-notebooks", None, UNKNOWN, False, [
                    ["data", 4.2 * GB, UNKNOWN, True, []],
                    ["notebooks", 0.03 * GB, UNKNOWN, False, []],
                ]],
                ["old-experiment", None, CAUTION, False, [
                    ["checkpoints", 9.6 * GB, CAUTION, True, []],
                    ["logs", 2.4 * GB, SAFE, True, []],
                    ["__pycache__", 0.3 * GB, SAFE, True, []],
                ]],
            ]],
        ]],
        ["Public", 0.4 * GB, UNKNOWN, True, []],
    ]],
    ["pagefile.sys", 16.0 * GB, LOCKED, False, []],
    ["hiberfil.sys", 6.4 * GB, LOCKED, False, []],
    ["$Recycle.Bin", 4.3 * GB, SAFE, True, []],
    ["$WinREAgent", 0.9 * GB, SAFE, True, []],
]


class Builder:
    def __init__(self):
        self.names, self.parent, self.size = [], [], []
        self.mtime, self.isdir, self.risk, self.count = [], [], [], []

    def add(self, name, parent, size, isdir, risk, count):
        i = len(self.names)
        self.names.append(name)
        self.parent.append(parent)
        self.size.append(int(size))
        self.mtime.append(MTIME)
        self.isdir.append(1 if isdir else 0)
        self.risk.append(risk)
        self.count.append(count)
        return i

    def build(self, node, parent):
        name, explicit, risk, collapsed, kids = node
        isdir = bool(kids) or collapsed   # 折叠的整块目录仍然是目录
        if not kids:
            size = explicit or 0
            cnt = 1 if not isdir else max(1, int(size / (12 * 1024)))
            return self.add(name, parent, size, isdir, risk, cnt), size

        i = self.add(name, parent, 0, True, risk, 0)
        total = count = 0
        for k in kids:
            _ci, cs = self.build(k, i)
            total += cs
            count += int(self.count[_ci]) if not self.isdir[_ci] else int(self.count[_ci])
        self.size[i] = int(total)
        self.count[i] = count
        return i, total


def main():
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    b = Builder()
    root = b.add(ROOT, -1, 0, True, UNKNOWN, 0)
    total = count = 0
    for node in TREE:
        _i, s = b.build(node, root)
        total += s
        count += b.count[_i]
    b.size[root] = int(total)
    b.count[root] = count

    out = {
        "key": "DEMO",
        "label": "演示数据",
        "root": ROOT,
        "sep": SEP,
        "platform": "win32",
        "scanned_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed": 42.6,
        "threshold": 16384,
        "total_bytes": int(total),
        "file_count": count,
        "dir_count": len(b.names),
        "denied": [],
        "denied_count": 0,
        "names": b.names, "parent": b.parent, "size": b.size,
        "mtime": b.mtime, "isdir": b.isdir, "risk": b.risk, "count": b.count,
    }
    path = os.path.join(base, "data", "scan_DEMO.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("节点 %d，总计 %.1f GB -> %s" % (len(b.names), total / GB, path))


if __name__ == "__main__":
    main()
