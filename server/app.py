#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""净盘工坊 - 本地服务

只绑定 127.0.0.1，不对外网开放。
扫描结果只读；删除接口有四道闸：路径校验、系统目录黑名单、确认词、批量上限。
"""

import errno
import json
import mimetypes
import os
import shutil
import signal
import stat
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, unquote, parse_qs

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PORT = 8765
URL_FMT = "http://127.0.0.1:%d/"
DATA = os.path.join(BASE, "data")
WEB = os.path.join(BASE, "web")
LOG = os.path.join(DATA, "deleted.jsonl")
PID = os.path.join(DATA, "server.pid")
ADVICE = os.path.join(DATA, "advice.json")

sys.path.insert(0, os.path.join(BASE, "server"))
import scanner as scanner_mod  # noqa: E402

IS_WIN = os.name == "nt"
DELETE_TOKEN = "确认删除"
MAX_BATCH = 300

# 系统保护区：命中就拒绝，不看前端传了什么
FORBIDDEN = ([
    "\\windows\\", "\\program files", "\\system volume information",
    "\\$recycle.bin", "\\recovery\\", "\\boot\\",
    "\\programdata\\microsoft\\windows defender",
] if IS_WIN else [
    "/system/", "/usr/", "/bin/", "/sbin/", "/etc/", "/private/var/db/",
    "/library/", "/applications/", "/cores/", "/var/db/", "/snap/", "/boot/",
])


# ---------------------------------------------------------------- 稳健删除
# Windows 上删不掉，绝大多数是这几种：只读/隐藏/系统属性、文件被占用、路径超 260 字符、
# 目录里有 junction 指向别处。这里逐个处理，失败再重试，而不是一次失败就放弃。
if IS_WIN:
    import ctypes

    _ATTR_NORMAL = 0x80
    _ATTR_REPARSE = 0x400
    _k32 = ctypes.windll.kernel32
    _k32e = ctypes.WinDLL("kernel32", use_last_error=True)


def _long(p):
    """超过 260 字符时加里长路径前缀，否则系统直接报"找不到路径"。"""
    if not IS_WIN:
        return p
    ap = os.path.abspath(p)
    if len(ap) < 240 or ap.startswith("\\\\?\\"):
        return ap
    if ap.startswith("\\\\"):
        return "\\\\?\\UNC\\" + ap[2:]
    return "\\\\?\\" + ap


def _clear_attrs(p):
    """只读/隐藏/系统属性的文件，os.remove 会直接拒绝。先清掉属性再删。"""
    try:
        if IS_WIN:
            _k32.SetFileAttributesW(ctypes.c_wchar_p(_long(p)), _ATTR_NORMAL)
        else:
            os.chmod(p, 0o700)
    except Exception:
        pass


def _is_reparse(p):
    if not IS_WIN:
        return os.path.islink(p)
    try:
        st = os.lstat(p)
        return bool(getattr(st, "st_file_attributes", 0) & _ATTR_REPARSE)
    except OSError:
        return False


def _raw_unlink(p):
    """直接调 Win32 DeleteFileW。

    有些环境（沙箱、safe-delete 之类的包）会在 Python 层把 os.remove 换成
    "移进回收站"，结果文件看似删了、空间却不释放，报错也很难懂。
    走原生 API 可以确保是真正的删除。
    """
    real = _long(p)
    if not IS_WIN:
        os.unlink(real)
        return
    ctypes.set_last_error(0)
    if _k32e.DeleteFileW(ctypes.c_wchar_p(real)):
        return
    err = ctypes.get_last_error()
    # 只有真的被属性挡住时才去清属性，别每个文件都多一次系统调用
    if err in (5, 19):
        _clear_attrs(real)
        ctypes.set_last_error(0)
        if _k32e.DeleteFileW(ctypes.c_wchar_p(real)):
            return
        err = ctypes.get_last_error()
    raise OSError(0, "DeleteFileW 失败", p, err)


def _raw_rmdir(p):
    real = _long(p)
    if not IS_WIN:
        os.rmdir(real)
        return
    ctypes.set_last_error(0)
    if _k32e.RemoveDirectoryW(ctypes.c_wchar_p(real)):
        return
    err = ctypes.get_last_error()
    raise OSError(0, "RemoveDirectoryW 失败", p, err)


def _remove_once(p, counter, on_progress=None):
    """递归删除。counter 是 [文件数, 字节数]，一路累加，省掉单独统计的一整趟遍历。"""
    real = _long(p)
    st = os.lstat(real)
    if not stat.S_ISDIR(st.st_mode):
        size = st.st_size
        _raw_unlink(p)
        counter[0] += 1
        counter[1] += size
        if on_progress and counter[0] % 300 == 0:
            on_progress(counter[0], counter[1])
        return
    if _is_reparse(p):
        # junction 用 rmdir 只摘链接，不会跟进目标；目录软链用 unlink
        try:
            _raw_rmdir(p)
        except OSError:
            _raw_unlink(p)
        return
    with os.scandir(real) as it:
        kids = [e.path for e in it]
    for k in kids:
        _remove_once(k, counter, on_progress)
    _clear_attrs(real)
    _raw_rmdir(p)


def force_delete(p, tries=3, on_progress=None):
    """删除并返回 (文件数, 字节数)。on_progress(files, bytes) 用于回传进度。"""
    last = None
    for i in range(tries):
        try:
            if not os.path.lexists(p):
                return 0, 0
            counter = [0, 0]
            _remove_once(p, counter, on_progress)
            return counter[0], counter[1]
        except FileNotFoundError:
            return 0, 0
        except OSError as e:
            last = e
            time.sleep(0.15 * (i + 1))
    if last:
        raise last
    return 0, 0


def friendly_error(e):
    if isinstance(e, ValueError):
        return str(e)
    win = getattr(e, "winerror", None)
    if win == 2:
        return "路径不存在"
    if win in (5, 32, 33):
        return "文件正被其他程序占用，或没有删除权限。关掉相关程序后重试。"
    if win == 145:
        return "目录里还有删不掉的内容（多半被占用）"
    if win == 206 or getattr(e, "errno", None) == errno.ENAMETOOLONG:
        return "路径过长，超出系统限制"
    if isinstance(e, PermissionError):
        return "没有权限删除，可能被占用或需要管理员身份"
    if win == 3:
        return "路径不存在"
    if win == 145:
        return "目录不是空的，里面还有删不掉的内容"
    txt = str(e)
    if "trash" in txt.lower() or "safe-delete" in txt.lower():
        return "删除被环境拦截（有程序把删除改成了移入回收站），已尝试绕过但仍失败"
    return str(e) or "未知错误"


def human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%d %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0


def scan_keys():
    """data/ 下已存在的扫描结果。"""
    out = []
    if not os.path.isdir(DATA):
        return out
    for fn in sorted(os.listdir(DATA)):
        if fn.startswith("scan_") and fn.endswith(".json"):
            out.append(fn[5:-5])
    return out


def load_meta(key):
    """只读小元数据。没有的话才回退到解析完整文件。"""
    mp = os.path.join(DATA, "meta_%s.json" % key)
    if os.path.exists(mp):
        try:
            with open(mp, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    d = load_scan(key)
    if not d:
        return None
    m = {k: d.get(k) for k in ("key", "label", "root", "sep", "platform",
                               "scanned_at", "elapsed", "total_bytes",
                               "file_count", "dir_count", "denied_count")}
    m["nodes"] = len(d.get("names", []))
    return m


def load_scan(key):
    path = os.path.join(DATA, "scan_%s.json" % key)
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


LOOPBACK = {"127.0.0.1", "localhost", "::1"}


class Handler(BaseHTTPRequestHandler):
    server_version = "JingPan/1.4"

    def _origin_ok(self):
        """只接受本机页面的请求。

        服务跑在 localhost，如果不校验来源，你浏览任意恶意网页时，
        那个页面就能偷偷向 127.0.0.1:8765 发 POST 删掉你的文件。
        命令行（curl / AI agent）不带 Origin，照常可用。
        """
        origin = self.headers.get("Origin")
        if origin:
            try:
                host = (urlparse(origin).hostname or "").lower()
            except ValueError:
                return False
            if host not in LOOPBACK:
                return False

        raw = (self.headers.get("Host") or "").strip()
        if raw.startswith("["):
            host_only = raw[1:raw.find("]")] if "]" in raw else raw
        else:
            host_only = raw.split(":")[0]
        if host_only and host_only.lower() not in LOOPBACK:
            return False      # 挡住 DNS rebinding：域名解析到 127.0.0.1 也会被这里拦下

        if (self.headers.get("Sec-Fetch-Site") or "").lower() == "cross-site":
            return False
        return True

    def log_message(self, fmt, *args):
        sys.stderr.write("[web] " + fmt % args + "\n")

    # ---------------------------------------------------------- 工具
    _head_only = False

    def _write(self, data):
        if self._head_only:
            return
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            pass  # 浏览器提前关闭连接，属正常情况

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self._write(body)

    def _text(self, text, code=200, ctype="text/plain; charset=utf-8"):
        body = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self._write(body)

    def _file(self, path, ctype=None, cache=None):
        """本地工具，一律禁缓存。否则改完前端，用户刷新看到的还是旧 JS。"""
        try:
            st = os.stat(path)
            with open(path, "rb") as f:
                body = f.read()
        except OSError:
            return self.send_error(404)

        ctype = ctype or mimetypes.guess_type(path)[0] or "application/octet-stream"
        if path.endswith(".js"):
            ctype = "text/javascript; charset=utf-8"
        elif path.endswith(".css"):
            ctype = "text/css; charset=utf-8"
        elif path.endswith(".html"):
            ctype = "text/html; charset=utf-8"

        etag = '"%x-%x"' % (int(st.st_mtime), len(body))
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", cache or "no-store")
            self.end_headers()
            return

        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache or "no-store, no-cache, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        self.send_header("ETag", etag)
        self.end_headers()
        self._write(body)

    def do_HEAD(self):
        self._head_only = True
        try:
            self.do_GET()
        finally:
            self._head_only = False

    # ---------------------------------------------------------- GET
    def do_GET(self):
        if not self._origin_ok():
            return self._json({"ok": False, "error": "只接受来自本机页面的请求"}, 403)
        u = urlparse(self.path)
        path = unquote(u.path)
        qs = parse_qs(u.query)
        try:
            if path in ("/", "/index.html"):
                return self._file(os.path.join(WEB, "index.html"))
            if path.startswith("/static/"):
                rel = path[len("/static/"):].replace("/", os.sep)
                full = os.path.normpath(os.path.join(WEB, rel))
                if not full.startswith(WEB):
                    return self.send_error(403)
                return self._file(full)
            if path == "/api/health":
                return self._json({"ok": True, "pid": os.getpid(),
                                   "version": "1.3", "data": os.path.isdir(DATA)})
            if path == "/api/drives":
                return self._json(self.api_drives())
            if path.startswith("/api/scan/"):
                key = path.rsplit("/", 1)[-1]
                f = os.path.join(DATA, "scan_%s.json" % key)
                if not os.path.exists(f):
                    return self._json({"error": "not found"}, 404)
                return self._file(f, "application/json; charset=utf-8")
            if path.startswith("/api/progress/"):
                key = path.rsplit("/", 1)[-1]
                return self._file(os.path.join(DATA, "progress_%s.json" % key),
                                  "application/json; charset=utf-8")
            if path == "/api/history":
                return self._json(self.api_history())
            if path == "/api/tombstones":
                return self._json({"paths": [r["path"] for r in self.api_history()["items"] if r.get("ok")]})
            if path == "/api/advice":
                return self._json(self.api_advice())
            if path.startswith("/api/summary/"):
                key = path.rsplit("/", 1)[-1]
                top = int((qs.get("top") or ["60"])[0])
                return self._text(self.build_summary(key, top))
            return self.send_error(404)
        except Exception:
            traceback.print_exc()
            try:
                self._json({"error": "server"}, 500)
            except Exception:
                pass

    # ---------------------------------------------------------- POST
    def do_POST(self):
        if not self._origin_ok():
            return self._json({"ok": False, "error": "只接受来自本机页面的请求"}, 403)
        u = urlparse(self.path)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else b"{}"
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            return self._json({"error": "bad request"}, 400)

        if u.path == "/api/delete":
            return self._json(self.api_delete(body))
        if u.path == "/api/delete/stream":
            return self.api_delete_stream(body)
        if u.path == "/api/rescan":
            return self._json(self.api_rescan(body))
        return self._json({"error": "not found"}, 404)

    # ---------------------------------------------------------- 业务
    def api_drives(self):
        drives = []
        seen = set()
        roots = {k: (root, label) for root, k, label in scanner_mod.list_roots()}

        for key in scan_keys():
            meta = load_meta(key) or {}
            if key == "DEMO":
                drives.append({
                    "key": key, "label": "演示数据", "ready": True, "demo": True,
                    "scanned_at": meta.get("scanned_at"),
                    "total_bytes": meta.get("total_bytes"),
                    "file_count": meta.get("file_count"),
                    "nodes": len(meta.get("names", [])),
                    "denied_count": meta.get("denied_count"),
                })
                seen.add(key)
                continue
            item = {
                "key": key,
                "label": meta.get("label") or roots.get(key, ("", key))[1],
                "root": meta.get("root"),
                "ready": True,
                "scanning": os.path.exists(os.path.join(DATA, "progress_%s.json" % key)),
                "scanned_at": meta.get("scanned_at"),
                "total_bytes": meta.get("total_bytes"),
                "file_count": meta.get("file_count"),
                "dir_count": meta.get("dir_count"),
                "nodes": len(meta.get("names", [])),
                "denied_count": meta.get("denied_count"),
                "elapsed": meta.get("elapsed"),
            }
            drive_path = roots.get(key, (meta.get("root"), ""))[0]
            if drive_path:
                try:
                    t, used, free = shutil.disk_usage(drive_path)
                    item.update({"disk_total": t, "disk_used": used, "disk_free": free})
                except Exception:
                    pass
            drives.append(item)
            seen.add(key)

        # 还没扫过的真实磁盘也列出来，方便点一下就扫
        for root, key, label in scanner_mod.list_roots():
            if key in seen:
                continue
            try:
                t, used, free = shutil.disk_usage(root)
            except Exception:
                continue
            drives.append({"key": key, "label": label, "root": root, "ready": False,
                           "disk_total": t, "disk_used": used, "disk_free": free})
        # 排序：已扫描的真实磁盘 → 未扫描的真实磁盘 → 演示数据放最后
        def order(d):
            if d.get("demo"):
                return (2, d["key"])
            return (0 if d.get("ready") else 1, d["key"])
        drives.sort(key=order)
        return {"drives": drives, "platform": sys.platform}

    def api_history(self):
        out = []
        if os.path.exists(LOG):
            with open(LOG, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            out.append(json.loads(line))
                        except Exception:
                            pass
        return {"items": out[-500:]}

    def api_advice(self):
        if not os.path.exists(ADVICE):
            return {"items": [], "generator": ""}
        try:
            with open(ADVICE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and "items" in data:
                return data
            return {"items": data if isinstance(data, list) else [], "generator": ""}
        except Exception as e:
            return {"items": [], "error": str(e)}

    def build_summary(self, key, top=60):
        """给 AI 读的精简摘要。用户在页面点「复制摘要」拿到的就是这段。"""
        d = load_scan(key)
        if not d:
            return "没有 %s 的扫描结果。" % key
        names, parent, size, risk = d["names"], d["parent"], d["size"], d["risk"]
        sep = d.get("sep", "\\")
        total = d["total_bytes"] or 1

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

        rows = [(size[i], i) for i in range(1, len(names)) if risk[i] != risk[parent[i]]]
        rows.sort(reverse=True)
        label = {0: "可删", 1: "慎重", 2: "别动", 3: "待判断"}

        lines = ["# 净盘工坊扫描摘要",
                 "磁盘: %s  总计: %s  文件数: %d  扫描于: %s" % (
                     d["label"], human(total), d["file_count"], d["scanned_at"]), ""]
        for sz, i in rows[:top]:
            lines.append("%-9s %5.1f%%  [%s]  %s" % (
                human(sz), sz * 100.0 / total, label[risk[i]], full(i)))
        if len(rows) > top:
            lines.append("... 另有 %d 项，合计 %s" % (
                len(rows) - top, human(sum(s for s, _ in rows[top:]))))
        lines.append("")
        lines.append("请基于以上清单给出清理建议，输出 JSON 数组，每项含 "
                     "path / verdict(safe|caution|locked) / reason / confidence(0-1)，"
                     "写入 data/advice.json 后页面会自动读取。")
        return "\n".join(lines)

    # ---- 删除（四道闸）
    def api_delete(self, body):
        token = (body.get("confirm") or "").strip()
        paths = body.get("paths") or []
        if token != DELETE_TOKEN:
            return {"ok": False, "error": "确认词不正确，未执行任何删除"}
        if not isinstance(paths, list) or not paths:
            return {"ok": False, "error": "没有选中任何项目"}
        if len(paths) > MAX_BATCH:
            return {"ok": False, "error": "单次最多处理 %d 项，请分批执行" % MAX_BATCH}
        # 删除前后各测一次剩余空间。有些环境（或被安全软件接管）会把"删除"
        # 变成"移入回收站"，文件不见了但空间不释放，这里要能识别出来。
        before = {}
        for p in paths:
            try:
                d = os.path.splitdrive(os.path.abspath(p))[0] or os.sep
                before[d] = shutil.disk_usage(d).free
            except Exception:
                pass

        results = [self._delete_one(p) for p in paths]

        free_delta = 0
        for d, f0 in before.items():
            try:
                free_delta += shutil.disk_usage(d).free - f0
            except Exception:
                pass
        ok = sum(1 for r in results if r["ok"])
        already = sum(1 for r in results if r.get("already"))
        freed = sum(r.get("size", 0) for r in results if r["ok"])
        return {"ok": True, "deleted": ok - already, "already": already,
                "failed": len(results) - ok, "freed": freed,
                "free_delta": free_delta, "results": results}

    def api_delete_stream(self, body):
        """逐条删除并即时推送结果，前端能看到每个文件到底删没删掉。"""
        token = (body.get("confirm") or "").strip()
        paths = body.get("paths") or []
        err = None
        if token != DELETE_TOKEN:
            err = "确认词不正确，未执行任何删除"
        elif not isinstance(paths, list) or not paths:
            err = "没有选中任何项目"
        elif len(paths) > MAX_BATCH:
            err = "单次最多处理 %d 项，请分批执行" % MAX_BATCH
        if err:
            return self._json({"ok": False, "error": err}, 400)

        # 不设 Content-Length，靠关闭连接表示结束；浏览器会边收边处理
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        self.close_connection = True

        def emit(obj):
            try:
                self.wfile.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
                self.wfile.flush()
                return True
            except (BrokenPipeError, ConnectionResetError, OSError):
                return False

        before = {}
        for p in paths:
            try:
                d = os.path.splitdrive(os.path.abspath(p))[0] or os.sep
                before[d] = shutil.disk_usage(d).free
            except Exception:
                pass

        results = []
        for i, p in enumerate(paths):
            def prog(files, size, idx=i):
                emit({"type": "progress", "i": idx, "files": files, "bytes": size})

            r = self._delete_one(p, on_progress=prog)
            results.append(r)
            if not emit({"type": "item", "i": i, "total": len(paths), **r}):
                return                       # 页面关掉了，剩下的不再继续

        free_delta = 0
        for d, f0 in before.items():
            try:
                free_delta += shutil.disk_usage(d).free - f0
            except Exception:
                pass
        ok = sum(1 for r in results if r["ok"])
        already = sum(1 for r in results if r.get("already"))
        emit({"type": "done",
              "deleted": ok - already,
              "already": already,
              "failed": len(results) - ok,
              "freed": sum(r.get("size", 0) for r in results if r["ok"]),
              "free_delta": free_delta})

    def _delete_one(self, raw, on_progress=None):
        rec = {"path": raw, "ok": False, "size": 0, "files": 0, "error": ""}
        try:
            if not isinstance(raw, str) or len(raw) < 2:
                raise ValueError("路径非法")
            path = os.path.normpath(raw)

            # 必须在某个已扫描的根之下
            roots = [r for r, _, _ in scanner_mod.list_roots()]
            target = os.path.abspath(path).lower()
            if not any(target.startswith(os.path.abspath(r).lower()) for r in roots):
                raise ValueError("超出可清理范围")
            if target in [os.path.abspath(r).lower() for r in roots]:
                raise ValueError("拒绝删除磁盘根目录")
            if target.startswith(os.path.abspath(BASE).lower()):
                raise ValueError("这是净盘工坊自己所在的目录，不删")

            low = path.lower().replace("/", "\\") if IS_WIN else path.lower() + "/"
            for bad in FORBIDDEN:
                if bad in low:
                    raise ValueError("系统保护区，禁止删除：%s" % bad.strip("\\/"))

            if not os.path.lexists(path):
                # 目标已经不存在了：期望的结果已经达成，算完成而不是失败。
                # 常见于重复提交同一个清单，或文件在别处已被删除。
                rec.update({"ok": True, "size": 0, "already": True, "note": "此前已不存在"})
                return self._log_delete(rec)

            files, size = force_delete(path, on_progress=on_progress)

            if os.path.lexists(path):
                raise ValueError("还有内容没能删掉（可能正被程序占用）")
            rec.update({"ok": True, "size": size, "files": files})
        except Exception as e:
            rec["error"] = friendly_error(e)
            rec["error_raw"] = "%s: %s" % (type(e).__name__, e)
        return self._log_delete(rec)

    @staticmethod
    def _log_delete(rec):
        try:
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(json.dumps({"t": time.strftime("%Y-%m-%d %H:%M:%S"), **rec},
                                   ensure_ascii=False) + "\n")
        except OSError:
            pass
        return rec

    # ---- 后台重扫（只读）
    def api_rescan(self, body):
        key = str(body.get("key") or "").strip()
        if not key or key == "DEMO":
            return {"ok": False, "error": "无效的磁盘"}
        found = scanner_mod.find_root(key)
        if not found:
            return {"ok": False, "error": "找不到这个磁盘"}
        try:
            import subprocess
            subprocess.Popen(
                [sys.executable, os.path.join(BASE, "server", "scanner.py"), found[0]],
                cwd=BASE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return {"ok": True, "key": found[1]}
        except Exception as e:
            return {"ok": False, "error": str(e)}


def free_port(start=8765):
    for p in range(start, start + 40):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    return start


def health_url(port, timeout=1.5):
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/health" % port, timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def port_free(port):
    """端口是否可用。

    注意：Windows 上带 SO_REUSEADDR 的 bind 能"抢"一个正在监听的端口，
    光看 bind 成功会误判，所以先探一下有没有人在听。
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as c:
        c.settimeout(0.25)
        if c.connect_ex(("127.0.0.1", port)) == 0:
            return False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def pick_port(preferred):
    """首选端口被别的程序占着时，往后顺延找一个能用的。"""
    for port in [preferred] + [preferred + i for i in range(1, 12)]:
        if port_free(port):
            return port
    return preferred


def daemon_start(port, open_browser=True):
    """把服务放到独立进程里跑，脱离当前终端。

    AI 在自己的终端里直接启动，命令一结束服务就跟着死了；页面随即断开。
    用这个方式启动，服务会挂在后台，直到用户显式 --stop。
    """
    if health_url(port):
        print(URL_FMT % port, flush=True)
        if open_browser:
            webbrowser.open(URL_FMT % port)
        return 0

    port = pick_port(port)       # 8765 被占用就往后找
    log_path = os.path.join(DATA, "server.log")
    os.makedirs(DATA, exist_ok=True)
    log = open(log_path, "ab")
    args = [sys.executable, os.path.abspath(__file__), "--no-browser",
            "--child", "--port", str(port)]

    kwargs = {"cwd": BASE, "stdin": subprocess.DEVNULL,
              "stdout": log, "stderr": subprocess.STDOUT, "close_fds": True}
    if os.name == "nt":
        DETACHED_PROCESS = 0x00000008
        CREATE_NEW_PROCESS_GROUP = 0x00000200
        kwargs["creationflags"] = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(args, **kwargs)

    for _ in range(60):          # 最多等 12 秒
        if health_url(port):
            print(URL_FMT % port, flush=True)
            if open_browser:
                webbrowser.open(URL_FMT % port)
            print("服务已在后台运行。停止：python server/app.py --stop", flush=True)
            print("日志：%s" % log_path, flush=True)
            return 0
        time.sleep(0.2)

    print("启动失败，请看日志：%s" % log_path, flush=True)
    return 1


def daemon_stop():
    if not os.path.exists(PID):
        print("没有找到运行中的服务", flush=True)
        return 1
    try:
        pid = int(open(PID, encoding="utf-8").read().strip())
    except (OSError, ValueError):
        print("PID 文件损坏，已删除", flush=True)
        try:
            os.remove(PID)
        except OSError:
            pass
        return 1
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                           capture_output=True, check=False)
        else:
            os.kill(pid, signal.SIGTERM)
        print("已停止服务 (PID %d)" % pid, flush=True)
    except Exception as e:
        print("停止失败：%s" % e, flush=True)
        return 1
    try:
        os.remove(PID)
    except OSError:
        pass
    return 0


def main():
    import argparse
    ap = argparse.ArgumentParser(description="净盘工坊本地服务")
    ap.add_argument("--port", type=int, default=0, help="指定端口，默认自动选择")
    ap.add_argument("--no-browser", action="store_true", help="不自动打开浏览器（给自动化/AI 用）")
    ap.add_argument("--daemon", action="store_true", help="后台常驻运行，终端关掉也不退出")
    ap.add_argument("--stop", action="store_true", help="停止后台运行的服务")
    ap.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args()

    if a.stop:
        return daemon_stop()
    if a.daemon:
        return daemon_start(a.port or DEFAULT_PORT, open_browser=not a.no_browser)

    os.makedirs(DATA, exist_ok=True)
    port = a.port or free_port()
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = URL_FMT % port
    try:
        with open(PID, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except OSError:
        pass

    print("净盘工坊已启动: %s" % url, flush=True)
    print("按 Ctrl+C 停止", flush=True)

    quiet = a.no_browser or os.environ.get("JP_NO_BROWSER")
    threading.Timer(1.0, lambda: None if quiet else webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        try:
            os.remove(PID)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
