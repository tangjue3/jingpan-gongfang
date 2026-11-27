# -*- coding: utf-8 -*-
"""风险分类规则的回归测试。改规则后跑一遍：python tools/test_rules.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import scanner as S  # noqa: E402

CASES = [
    (r"C:\Windows", True, 2),
    (r"C:\Windows\System32", True, 2),
    (r"C:\Windows\Temp", True, 0),
    (r"C:\Windows\WinSxS", True, 2),
    (r"C:\Temp", True, 0),
    (r"C:\Users\demo\AppData\Local\Temp", True, 0),
    (r"C:\Program Files", True, 2),
    (r"C:\Program Files (x86)\Foo", True, 2),
    (r"C:\Users\demo", True, 3),
    (r"C:\Users\demo\Downloads", True, 1),
    (r"C:\Users\demo\AppData\Roaming", True, 1),
    (r"C:\Users\demo\AppData\Local", True, 3),
    (r"C:\Users\demo\AppData\Local\pip\cache", True, 0),
    (r"C:\Users\demo\AppData\Roaming\Tencent\WeChat\temp", True, 0),
    (r"C:\Users\demo\Downloads\node_modules", True, 0),
    (r"C:\$WinREAgent", True, 0),
    (r"C:\$RECYCLE.BIN", True, 0),
    (r"C:\Windows.old", True, 0),
    (r"C:\pagefile.sys", False, 2),
    (r"C:\hiberfil.sys", False, 2),
    (r"D:\work\a\node_modules", True, 0),
    (r"D:\work\proj\.venv\Lib\site-packages", True, 0),
    (r"D:\work\proj\__pycache__", True, 0),
    (r"D:\project\template", True, 3),
    (r"D:\temp\abc", True, 0),
    (r"D:\videos\movies", True, 1),
    (r"D:\随便一个资料目录", True, 3),
]


def main():
    rules = S.Rules()
    bad = 0
    for path, isdir, expect in CASES:
        low = path.lower().replace("\\", "/")
        name = os.path.basename(path).lower()
        got = rules.classify(low, name, isdir, 0, S.RISK_UNKNOWN)
        if got != expect:
            bad += 1
            print("FAIL  expect=%d got=%d  %s" % (expect, got, path))
    print("%d/%d 通过" % (len(CASES) - bad, len(CASES)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
