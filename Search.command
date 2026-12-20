#!/bin/zsh
set -eu
cd "$(dirname "$0")"
if [[ ! -x .venv/bin/python ]]; then
  echo 'Установите зависимости по инструкции в README.md'
  exit 1
fi
exec .venv/bin/python -m mailsearch.gui
