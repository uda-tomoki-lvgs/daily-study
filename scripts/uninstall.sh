#!/bin/sh
# launchd のジョブを解除する。投稿履歴や要約ストックは残る。
set -eu

LABEL="local.daily-study.post"
DEST="$HOME/Library/LaunchAgents/$LABEL.plist"

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
rm -f "$DEST"
echo "解除しました: $LABEL"
