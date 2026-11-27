#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""净盘工坊 - 磁盘扫描器

严格只读：只调用 scandir / stat，绝不打开、写入、删除任何用户文件。
每个卷输出一份独立 JSON（data/scan_<KEY>.json），不做任何跨卷合并。

用法:
    python server/scanner.py                 # 扫描所有磁盘
    python server/scanner.py C               # 只扫 C 盘（Windows）
    python server/scanner.py /               # 只扫根目录（macOS / Linux）
    python server/scanner.py --list          # 只列出可用磁盘
    python server/scanner.py --report C      # 打印已有扫描结果的摘要（给 AI 读）
"""

import argparse
import json
import os
import re
import stat
import sys
import time

IS_WIN = os.name == "nt"
REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)

RISK_SAFE, RISK_CAUTION, RISK_LOCKED, RISK_UNKNOWN = 0, 1, 2, 3
RISK_NAME = {0: "可删", 1: "慎重", 2: "别动", 3: "待判断"}

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(BASE, "data")


# ---------------------------------------------------------------- 卷发现
_ROOT_CACHE = {"t": 0.0, "v": []}
_ROOT_TTL = 5.0            # 缓存几秒，避免每个请求都去枚举磁盘


def _win_drive_ok(path):
    """只接受本地固定盘 / 可移动盘 / 内存盘。

    必须跳过网络盘（DRIVE_REMOTE）——已断开的映射盘会让 os.path.exists
    卡在 SMB 超时上，实测能把接口拖到 20 秒。
    """
    try:
        import ctypes
        DRIVE_REMOVABLE, DRIVE_FIXED, DRIVE_REMOTE, DRIVE_CDROM, DRIVE_RAMDISK = 2, 3, 4, 5, 6
        t = ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(path))
        return t in (DRIVE_FIXED, DRIVE_REMOVABLE, DRIVE_RAMDISK)
    except Exception:
        return True


def list_roots(force=False):
    """返回 [(root_path, key, label)]，key 用于文件名，必须 URL 安全。"""
    now = time.time()
    if not force and _ROOT_CACHE["v"] and now - _ROOT_CACHE["t"] < _ROOT_TTL:
        return _ROOT_CACHE["v"]

    out = []
    if IS_WIN:
        try:
            drives = os.listdrives()                      # Python 3.12+
        except AttributeError:
            import ctypes
            mask = ctypes.windll.kernel32.GetLogicalDrives()
            drives = [chr(65 + i) + ":\\" for i in range(26) if mask & (1 << i)]
        for d in drives:
            if not _win_drive_ok(d):
                continue
            try:
                if not os.path.exists(d):
                    continue
            except OSError:
                continue
            letter = d.rstrip("\\")[0].upper()
            out.append((d, letter, letter + ":"))
    else:
        if sys.platform == "darwin" and os.path.isdir("/Volumes"):
            for name in sorted(os.listdir("/Volumes")):
                p = os.path.join("/Volumes", name)
                if os.path.isdir(p) and not os.path.islink(p):
                    out.append((p, "V_" + _slug(name), name))
        out.insert(0, ("/", "ROOT", "/"))

    _ROOT_CACHE["t"] = now
    _ROOT_CACHE["v"] = out
    return out


def _slug(s):
    return re.sub(r"[^A-Za-z0-9_-]+", "_", s)[:40] or "vol"


def find_root(token):
    """把命令行参数解析成 (root, key, label)。"""
    for root, key, label in list_roots():
        if token.upper() in (key, label.upper(), root.upper().rstrip("\\/") + "\\", root.upper()):
            return root, key, label
    if os.path.isdir(token):
        return os.path.abspath(token), _slug(os.path.basename(token) or "root"), token
    return None


# ---------------------------------------------------------------- 风险规则
# 路径统一规范成小写、正斜杠后再匹配，避免正则里反斜杠转义的坑。
# 目录名可能出现在路径末尾，所以一律用 (/|$) 收尾，别只写 /windows/。

WIN_SAFE = [
    r"/windows/temp", r"/windows/prefetch", r"/windows/softwaredistribution/download",
    r"/windows/installer/\$patchcache\$", r"/windows/logs", r"/windows/minidump",
    r"/windows/livekernelreports", r"/windows\.old", r"/\$winreagent",
    r"/appdata/local/temp", r"/temp(/|$)", r"/tmp(/|$)", r"/\$recycle\.bin", r"/crashdumps",
    r"/appdata/local/microsoft/windows/inetcache",
    r"/appdata/local/microsoft/windows/explorer/(thumbcache|iconcache)",
    r"/appdata/local/microsoft/windows/webcache",
    r"/appdata/local/google/chrome/user data/.*/(cache|code cache|gpucache|service worker|shadercache)",
    r"/appdata/local/microsoft/edge/user data/.*/(cache|code cache|gpucache|service worker|shadercache)",
    r"/appdata/local/packages/.*/(localcache|tempstate)",
    r"/d3dscache", r"/nvidia/(dxcache|glcache)", r"/\.thumbnails",
    r"/appdata/local/(pip|npm-cache|yarn|pnpm)/cache", r"/appdata/local/npm-cache",
    r"/appdata/roaming/npm-cache", r"/node_modules", r"/\.venv", r"/venv(/|$)",
    r"/env/lib/python", r"/__pycache__", r"/\.pytest_cache", r"/\.mypy_cache",
    r"/\.gradle/(caches|daemon|wrapper/dists)", r"/appdata/local/jetbrains/.*/caches",
    r"/\.nuget/packages", r"/\.m2/repository", r"/\.cargo/registry", r"/\.cache(/|$)",
    r"/code cache", r"/gpucache", r"/service worker/(cachestorage|scriptcache)",
    r"/cache2(/|$)", r"/blob_storage", r"/wechat files/all users",
    r"/tencent/wechat/radium", r"/tencent/qqpcmgr/log", r"/appdata/roaming/tencent/[^/]*/temp",
    r"/wps cloud files/.*/backup",
]

WIN_LOCKED = [
    r"/windows(/|$)", r"/program files", r"/programdata/microsoft/windows defender",
    r"/system volume information", r"/recovery(/|$)", r"/efi(/|$)", r"/boot(/|$)",
]

WIN_CAUTION = [
    r"/downloads(/|$)", r"/desktop(/|$)", r"/documents(/|$)", r"/pictures(/|$)",
    r"/videos(/|$)", r"/music(/|$)", r"/appdata/roaming", r"/steamapps", r"/onedrive",
    r"/wechat files(/|$)",
]

POSIX_SAFE = [
    r"/library/caches", r"/\.cache(/|$)", r"/library/developer/xcode/(deriveddata|ios devicesupport|archives)",
    r"/library/developer/coresimulator", r"/private/var/folders", r"/\.trash",
    r"/library/containers/.*/data/library/caches", r"/\.npm/_cacache", r"/\.yarn/cache",
    r"/\.pnpm-store", r"/\.gradle/caches", r"/node_modules", r"/\.venv", r"/venv(/|$)",
    r"/__pycache__", r"/\.pytest_cache", r"/target/(debug|release)(/|$)",
    r"/\.cargo/registry", r"/\.m2/repository", r"/\.local/share/trash", r"/\.thumbnails",
    r"/tmp(/|$)", r"/var/tmp", r"/\.docker", r"/library/caches/pip", r"/\.conda/pkgs",
]

POSIX_LOCKED = [
    r"^/system(/|$)", r"^/usr(/|$)", r"^/bin(/|$)", r"^/sbin(/|$)", r"^/private/var/db",
    r"^/library(/|$)", r"^/applications(/|$)", r"^/cores(/|$)", r"^/etc(/|$)",
    r"^/var/lib(/|$)", r"^/snap(/|$)",
]

POSIX_CAUTION = [
    r"/downloads(/|$)", r"/desktop(/|$)", r"/documents(/|$)", r"/pictures(/|$)",
    r"/movies(/|$)", r"/music(/|$)", r"/library/application support", r"/\.config",
]

SAFE_EXTS = {".log", ".tmp", ".temp", ".dmp", ".etl", ".old", ".bak", ".~tmp",
             ".crdownload", ".part", ".hprof"}
CAUTION_EXTS = {".exe", ".msi", ".iso", ".dmg", ".pkg", ".zip", ".rar", ".7z", ".tar",
                ".gz", ".mp4", ".mkv", ".avi", ".mov", ".psd", ".ai", ".vmdk", ".vhd",
                ".img", ".pbd", ".whl", ".tgz"}

LOCKED_NAMES = {"pagefile.sys", "hiberfil.sys", "swapfile.sys", "bootmgr", "ntldr",
                "ntuser.dat", "bootsect.bak", "dumpstack.log.tmp"}

# 这类目录的宿命是「整个删掉重装」，展开里面毫无意义，只会把节点数撑到百万级。
COLLAPSE_WIN = [
    r"/node_modules", r"/\.venv", r"/venv/", r"/site-packages", r"/__pycache__", r"/\.git/",
    r"/\.gradle/caches", r"/\.nuget/packages", r"/\.m2/repository", r"/appdata/local/packages",
    r"/appdata/local/microsoft/windows", r"/appdata/local/google", r"/appdata/local/microsoft/edge",
    r"/appdata/local/mozilla", r"/appdata/local/temp", r"/appdata/local/npm-cache",
    r"/appdata/local/pip", r"/windows/winsxs", r"/windows/servicing", r"/windows/assembly",
    r"/windows/installer", r"/windows/softwaredistribution", r"/windows/system32",
    r"/windows/syswow64", r"/\$recycle.bin",
]
COLLAPSE_POSIX = [
    r"/node_modules", r"/\.venv", r"/venv/", r"/site-packages", r"/__pycache__", r"/\.git/",
    r"/library/caches", r"/\.npm/_cacache", r"/\.gradle/caches", r"/library/developer/xcode",
    r"/library/containers", r"/\.cache",
]

SMALL_DIR_BYTES = 2 * 1024 * 1024
TRUNCATE_MIN_CHILDREN = 8


class Rules:
    def __init__(self):
        if IS_WIN:
            rows = [(p, RISK_SAFE) for p in WIN_SAFE] + [(p, RISK_LOCKED) for p in WIN_LOCKED]
            self.strong = [(re.compile(p), r) for p, r in rows]
            self.caution = [(re.compile(p), RISK_CAUTION) for p in WIN_CAUTION]
            self.collapse = [re.compile(p) for p in COLLAPSE_WIN]
        else:
            rows = [(p, RISK_SAFE) for p in POSIX_SAFE] + [(p, RISK_LOCKED) for p in POSIX_LOCKED]
            self.strong = [(re.compile(p), r) for p, r in rows]
            self.caution = [(re.compile(p), RISK_CAUTION) for p in POSIX_CAUTION]
            self.collapse = [re.compile(p) for p in COLLAPSE_POSIX]

    def classify(self, low, name, is_dir, size, inherited=RISK_UNKNOWN):
        """先看精确规则；都不命中就继承父目录的判断，避免整片目录被染成噪声色。"""
        if name in LOCKED_NAMES:
            return RISK_LOCKED
        for rx, risk in self.strong:
            if rx.search(low):
                return risk
        for rx, risk in self.caution:
            if rx.search(low):
                return risk
        if not is_dir:
            ext = os.path.splitext(name)[1]
            if ext in SAFE_EXTS:
                return RISK_SAFE
            if ext in CAUTION_EXTS and size >= 50 * 1024 * 1024:
                return RISK_CAUTION
        return inherited

    def should_collapse(self, low):
        return any(rx.search(low) for rx in self.collapse)


class Scanner:
    def __init__(self, root, key=None, label=None, threshold=16 * 1024, out_dir=None,
                 progress_path=None):
        self.root = root
        self.key = key or _slug(root.rstrip("\\/") or "root")
        self.label = label or root
        self.sep = "\\" if IS_WIN else "/"
        self.threshold = threshold
        self.out_dir = out_dir or DATA
        self.progress_path = progress_path
        self.rules = Rules()

        self.names, self.parent, self.size = [], [], []
        self.mtime, self.isdir, self.risk, self.count, self.full = [], [], [], [], []

        self.n_files = self.n_dirs = 0
        self.file_bytes = 0
        self.denied = []
        self.t0 = time.time()
        self.last_report = 0.0

    def add(self, name, parent, size, mtime, isdir, risk, count=0, full=""):
        idx = len(self.names)
        self.names.append(name)
        self.parent.append(parent)
        self.size.append(size)
        self.mtime.append(mtime)
        self.isdir.append(1 if isdir else 0)
        self.risk.append(risk)
        self.count.append(count)
        self.full.append(full)
        return idx

    def report(self, force=False):
        now = time.time()
        if not force and now - self.last_report < 1.0:
            return
        self.last_report = now
        sys.stderr.write("[%s] 文件 %d  目录 %d  已扫 %.1f GB  节点 %d  用时 %.0fs\n" % (
            self.label, self.n_files, self.n_dirs, self.file_bytes / 1073741824.0,
            len(self.names), now - self.t0))
        sys.stderr.flush()
        if self.progress_path:
            try:
                with open(self.progress_path, "w", encoding="utf-8") as f:
                    json.dump({"key": self.key, "label": self.label, "files": self.n_files,
                               "dirs": self.n_dirs, "bytes": self.file_bytes,
                               "elapsed": round(now - self.t0, 1),
                               "nodes": len(self.names), "done": False}, f)
            except OSError:
                pass

    def size_only(self, path, depth):
        """只统计不建节点的快速递归（用于折叠目录）。"""
        total = count = 0
        if depth > 64:
            return 0, 0
        try:
            entries = list(os.scandir(path))
        except (PermissionError, OSError):
            self.denied.append(path)
            return 0, 0
        for e in entries:
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            attrs = getattr(st, "st_file_attributes", 0)
            if attrs & REPARSE or stat.S_ISLNK(st.st_mode):
                continue
            if stat.S_ISDIR(st.st_mode):
                self.n_dirs += 1
                b, c = self.size_only(e.path, depth + 1)
                total += b
                count += c
            else:
                self.n_files += 1
                self.file_bytes += st.st_size
                total += st.st_size
                count += 1
            if self.n_files % 5000 == 0:
                self.report()
        return total, count

    def walk(self, path, idx, depth):
        total = files_here = small_bytes = small_count = 0
        start_len = len(self.names)
        try:
            entries = list(os.scandir(path))
        except (PermissionError, OSError):
            self.denied.append(path)
            return 0, 0

        for e in entries:
            name_low = e.name.lower()
            if name_low == "system volume information":
                self.denied.append(e.path)
                continue
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            attrs = getattr(st, "st_file_attributes", 0)
            if attrs & REPARSE or stat.S_ISLNK(st.st_mode):
                continue                              # 跳过软链 / junction，防止循环
            low = e.path.lower().replace("\\", "/")

            if stat.S_ISDIR(st.st_mode):
                self.n_dirs += 1
                risk = self.rules.classify(low, name_low, True, 0, self.risk[idx])
                if depth < 60 and self.rules.should_collapse(low):
                    b, c = self.size_only(e.path, depth + 1)
                    self.add(e.name, idx, b, int(st.st_mtime), True, risk, c, e.path)
                    total += b
                    files_here += c
                else:
                    cidx = self.add(e.name, idx, 0, int(st.st_mtime), True, risk, 0, e.path)
                    sub, cnt = self.walk(e.path, cidx, depth + 1)
                    self.size[cidx] = sub
                    self.count[cidx] = cnt
                    total += sub
                    files_here += cnt
            else:
                self.n_files += 1
                files_here += 1
                sz = st.st_size
                self.file_bytes += sz
                total += sz
                if sz >= self.threshold:
                    risk = self.rules.classify(low, name_low, False, sz, self.risk[idx])
                    self.add(e.name, idx, sz, int(st.st_mtime), False, risk, 1, e.path)
                else:
                    small_bytes += sz
                    small_count += 1

            if self.n_files % 3000 == 0:
                self.report()

        if small_count:
            self.add("（%d 个小文件）" % small_count, idx, small_bytes, int(time.time()),
                     False, self.risk[idx], small_count, path + self.sep + "*")

        # 小目录整体塌缩：子树节点是连续分配的，直接截断即可
        if total < SMALL_DIR_BYTES and (len(self.names) - start_len) > TRUNCATE_MIN_CHILDREN:
            for arr in (self.names, self.parent, self.size, self.mtime,
                        self.isdir, self.risk, self.count, self.full):
                del arr[start_len:]

        self.report()
        return total, files_here

    def run(self):
        os.makedirs(self.out_dir, exist_ok=True)
        sys.setrecursionlimit(20000)
        self.report(force=True)          # 立刻落一份进度，避免前端首次轮询扑空
        root = self.add(self.label, -1, 0, int(time.time()), True, RISK_UNKNOWN, 0, self.root)
        total, _ = self.walk(self.root, root, 0)
        self.size[root] = total

        out = {
            "key": self.key,
            "label": self.label,
            "root": self.root,
            "sep": self.sep,
            "platform": sys.platform,
            "scanned_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "elapsed": round(time.time() - self.t0, 1),
            "threshold": self.threshold,
            "total_bytes": total,
            "file_count": self.n_files,
            "dir_count": self.n_dirs,
            "denied": self.denied[:200],
            "denied_count": len(self.denied),
            "names": self.names, "parent": self.parent, "size": self.size,
            "mtime": self.mtime, "isdir": self.isdir, "risk": self.risk,
            "count": self.count,
        }
        path = os.path.join(self.out_dir, "scan_%s.json" % self.key)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, separators=(",", ":"))

        # 单独存一份小元数据：服务端生成标签页时只读这个，不用解析几十兆的完整数据
        meta = {k: out[k] for k in ("key", "label", "root", "sep", "platform",
                                    "scanned_at", "elapsed", "total_bytes",
                                    "file_count", "dir_count", "denied_count")}
        meta["nodes"] = len(self.names)
        with open(os.path.join(self.out_dir, "meta_%s.json" % self.key), "w",
                  encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, separators=(",", ":"))
        if self.progress_path and os.path.exists(self.progress_path):
            try:
                os.remove(self.progress_path)
            except OSError:
                pass
        sys.stderr.write("[%s] 完成：%d 节点，%.1f GB，用时 %.1fs -> %s\n" % (
            self.label, len(self.names), total / 1073741824.0, time.time() - self.t0, path))
        return path


# ---------------------------------------------------------------- 摘要报告
def human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%d %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0


def report(key, top=40, risk_filter=None):
    path = os.path.join(DATA, "scan_%s.json" % key)
    if not os.path.exists(path):
        print("没有 %s 的扫描结果，先跑一次扫描。" % key)
        return 1
    with open(path, "r", encoding="utf-8") as f:
        d = json.load(f)

    names, parent, size, risk = d["names"], d["parent"], d["size"], d["risk"]
    sep = d.get("sep", "\\")

    def full(i):
        parts = []
        while i >= 0:
            parts.append(names[i])
            i = parent[i]
        parts.reverse()
        out = parts[0]
        for p in parts[1:]:
            out = out + ("" if out.endswith(sep) else sep) + p
        return out

    # 只取「父级风险不同」的节点，避免父子重复累加
    roots = [(size[i], i) for i in range(1, len(names))
             if risk[i] != risk[parent[i]] and (risk_filter is None or risk[i] == risk_filter)]
    roots.sort(reverse=True)
    total = d["total_bytes"]

    print("%s  总计 %s  |  %d 个文件  |  扫描于 %s" % (
        d["label"], human(total), d["file_count"], d["scanned_at"]))
    print("-" * 78)
    print("%-10s %-7s %-8s %s" % ("大小", "占比", "建议", "路径"))
    for sz, i in roots[:top]:
        print("%-10s %-7s %-8s %s" % (
            human(sz), "%.1f%%" % (sz * 100.0 / total if total else 0),
            RISK_NAME[risk[i]], full(i)))
    if len(roots) > top:
        print("... 另有 %d 项，合计 %s" % (
            len(roots) - top, human(sum(s for s, _ in roots[top:]))))
    return 0


def main():
    ap = argparse.ArgumentParser(description="净盘工坊扫描器（只读）")
    ap.add_argument("target", nargs="?", help="盘符 / 挂载点；留空则扫描全部")
    ap.add_argument("--list", action="store_true", help="列出可用磁盘")
    ap.add_argument("--report", metavar="KEY", help="打印已有扫描结果的摘要")
    ap.add_argument("--top", type=int, default=40, help="摘要显示条数")
    ap.add_argument("--threshold", type=int, default=16 * 1024)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    if a.list:
        for root, key, label in list_roots():
            mark = "已扫描" if os.path.exists(os.path.join(DATA, "scan_%s.json" % key)) else "未扫描"
            print("%-16s %-10s %s" % (label, key, mark))
        return 0

    if a.report:
        return report(a.report, a.top)

    if a.target:
        found = find_root(a.target)
        if not found:
            print("找不到这个路径：%s" % a.target, file=sys.stderr)
            return 1
        targets = [found]
    else:
        targets = list_roots()

    for root, key, label in targets:
        prog = os.path.join(DATA, "progress_%s.json" % key)
        Scanner(root, key, label, a.threshold, a.out, prog).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
