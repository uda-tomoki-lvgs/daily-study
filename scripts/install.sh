#!/bin/sh
# launchd に毎日 8:50 起動のジョブを登録する。登録し直す場合もこのスクリプトを実行する。
set -eu

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LABEL="local.daily-study.post"
PYTHON="${PYTHON:-/opt/homebrew/bin/python3}"
DEST="$HOME/Library/LaunchAgents/$LABEL.plist"

if [ ! -x "$PYTHON" ]; then
    echo "python3 が見つかりません: $PYTHON（PYTHON=/path/to/python3 で指定してください）" >&2
    exit 1
fi

mkdir -p "$ROOT/logs" "$HOME/Library/LaunchAgents"
sed -e "s|__ROOT__|$ROOT|g" -e "s|__PYTHON__|$PYTHON|g" \
    "$ROOT/launchd/$LABEL.plist.template" > "$DEST"

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$DEST"
echo "登録しました: $DEST"
