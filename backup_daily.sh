#!/bin/bash
export PATH="$HOME/.local/bin:$PATH"
set -e
APP_DIR="/srv/apps/syllabus"
BAK_DIR="$APP_DIR/backups"
FILE="$BAK_DIR/syllabus_$(date +%Y%m%d).tar.gz"
tar -czf "$FILE" -C "$APP_DIR" data uploads
find "$BAK_DIR" -name "syllabus_*.tar.gz" -mtime +14 -delete
if command -v rclone >/dev/null 2>&1 && rclone listremotes | grep -q "^gdrive:$"; then
  rclone copy "$FILE" gdrive:STM_Syllabus_Backups/
  rclone delete gdrive:STM_Syllabus_Backups/ --min-age 30d
fi
