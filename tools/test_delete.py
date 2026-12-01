# -*- coding: utf-8 -*-
"""删除接口的安全闸测试。跑之前会自建一个临时目录，只删自己造的东西。"""
import json
import os
import shutil
import tempfile
import urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "http://127.0.0.1:8765/api/delete"
TEST = os.path.join(tempfile.gettempdir(), "jingpan_deltest")


def post(payload):
    req = urllib.request.Request(
        URL, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def main():
    if os.path.exists(TEST):
        shutil.rmtree(TEST)
    os.makedirs(os.path.join(TEST, "sub"))
    with open(os.path.join(TEST, "a.bin"), "wb") as f:
        f.write(b"x" * 200000)
    with open(os.path.join(TEST, "sub", "b.bin"), "wb") as f:
        f.write(b"y" * 50000)
    print("准备测试目录:", TEST)

    checks = []

    r = post({"confirm": "yes", "paths": [TEST]})
    checks.append(("错误确认词被拒绝", (not r.get("ok")) and os.path.exists(TEST)))

    r = post({"confirm": "确认删除", "paths": [r"C:\Windows\System32"]})
    ok = (not r["results"][0]["ok"]) and "禁止删除" in r["results"][0]["error"]
    checks.append(("系统目录被拒绝", ok))

    r = post({"confirm": "确认删除", "paths": ["D:\\"]})
    ok = (not r["results"][0]["ok"])
    checks.append(("磁盘根被拒绝", ok))

    # 目标本来就不存在时，期望结果已经达成，应算完成而不是失败
    # （重复提交同一份清单、或文件在别处已被删，都会走到这里）
    r = post({"confirm": "确认删除", "paths": [r"D:\不存在的目录xyz"]})
    item = r["results"][0]
    checks.append(("已不存在的路径按完成处理", item["ok"] and item.get("already")))

    r = post({"confirm": "确认删除", "paths": [TEST]})
    ok = r["ok"] and r["deleted"] == 1 and (not os.path.exists(TEST)) and r["freed"] >= 250000
    checks.append(("正常目录可删除并释放空间", ok))

    bad = 0
    for name, passed in checks:
        print(("通过  " if passed else "失败  ") + name)
        if not passed:
            bad += 1
    print("%d/%d 通过" % (len(checks) - bad, len(checks)))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
