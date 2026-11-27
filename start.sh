#!/usr/bin/env bash
# 净盘工坊 - macOS / Linux 启动脚本
set -e
cd "$(dirname "$0")"

PY=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1; then PY="$c"; break; fi
done

if [ -z "$PY" ]; then
  echo "没有找到 Python，请先安装 Python 3.9 或更新版本。"
  exit 1
fi

echo "正在启动净盘工坊，浏览器会自动打开…"
exec "$PY" server/app.py
