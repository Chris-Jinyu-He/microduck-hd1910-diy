#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
    echo '请先按 README.md 创建 Python 虚拟环境。'
    read -r pause
    exit 1
fi
exec .venv/bin/python -B run.py
