#!/bin/zsh
set -eu
cd "$(dirname "$0")"
if [[ ! -x .venv/bin/python ]]; then
  echo '请先按 README.md 创建 Python 虚拟环境。'
  exit 1
fi
echo '如未登录，请先配置本机连接并双击「连接机器鸭.command」。'
exec .venv/bin/python -Bu mac_control.py
