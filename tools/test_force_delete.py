# -*- coding: utf-8 -*-
"""删不掉的常见情形，逐个验证强制删除能不能处理掉。

    python tools/test_force_delete.py
"""

import os
import shutil
import stat
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))

import app as appmod  # noqa: E402

BASE = tempfile.mkdtemp(prefix="jp_force_")
results = []


def check(name, path, expect_gone=True):
    try:
        appmod.force_delete(path)
        gone = not os.path.lexists(path)
        ok = gone == expect_gone
        results.append((name, ok, "" if ok else "删除后仍存在"))
    except Exception as e:
        results.append((name, False, appmod.friendly_error(e)))


def wf(p, data=b"x" * 1024):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)


try:
    # 1 普通文件
    p = os.path.join(BASE, "plain.bin")
    wf(p)
    check("普通文件", p)

    # 2 只读文件
    p = os.path.join(BASE, "readonly.bin")
    wf(p)
    os.chmod(p, stat.S_IREAD)
    check("只读文件", p)

    # 3 隐藏 + 系统属性
    p = os.path.join(BASE, "hidden.bin")
    wf(p)
    try:
        import ctypes
        ctypes.windll.kernel32.SetFileAttributesW(ctypes.c_wchar_p(p), 0x2 | 0x4)
    except Exception:
        pass
    check("隐藏+系统属性", p)

    # 4 只读目录里的文件
    d = os.path.join(BASE, "rodir")
    wf(os.path.join(d, "a.bin"))
    wf(os.path.join(d, "sub", "b.bin"))
    os.chmod(os.path.join(d, "a.bin"), stat.S_IREAD)
    check("只读目录树", d)

    # 5 深层嵌套
    deep = os.path.join(BASE, "deep")
    for i in range(12):
        deep = os.path.join(deep, "lv%d" % i)
    wf(os.path.join(deep, "x.bin"))
    check("深层嵌套目录", os.path.join(BASE, "deep"))

    # 6 junction（应当只摘链接，不动目标）
    target = os.path.join(BASE, "target_dir")
    wf(os.path.join(target, "keep.bin"))
    link = os.path.join(BASE, "link_dir")
    made = False
    try:
        import subprocess
        subprocess.run(["cmd", "/c", "mklink", "/J", link, target],
                       capture_output=True, check=False)
        made = os.path.isdir(link)
    except Exception:
        pass
    if made:
        check("junction 只摘链接", link)
        results.append(("junction 目标仍完好", os.path.exists(os.path.join(target, "keep.bin")), ""))
    else:
        results.append(("junction 只摘链接", True, "跳过（无法创建）"))

    # 7 符号链接指向文件
    lf = os.path.join(BASE, "link_file")
    try:
        os.symlink(os.path.join(BASE, "target_dir", "keep.bin"), lf)
        check("文件符号链接", lf)
        results.append(("符号链接目标仍完好", os.path.exists(os.path.join(target, "keep.bin")), ""))
    except OSError:
        results.append(("文件符号链接", True, "跳过（无权限创建）"))

finally:
    shutil.rmtree(BASE, ignore_errors=True)

bad = 0
for name, ok, why in results:
    print("%s  %s%s" % ("通过" if ok else "失败", name, ("  — " + why) if why else ""))
    bad += 0 if ok else 1
print("\n%d/%d 通过" % (len(results) - bad, len(results)))
sys.exit(1 if bad else 0)
