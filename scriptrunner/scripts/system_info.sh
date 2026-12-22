#!/usr/bin/env bash
# @name: System Info
# @description: Display host, OS, kernel, uptime, memory, and disk usage
# @requires: uname, df

set -euo pipefail

echo "=== System Info ==="
echo "Host:    $(hostname 2>/dev/null || echo unknown)"
echo "Kernel:  $(uname -srm)"
echo "Date:    $(date '+%Y-%m-%d %H:%M:%S')"
if command -v free >/dev/null 2>&1; then
    echo ""
    echo "--- Memory ---"
    free -h
fi
echo ""
echo "--- Disk ---"
df -h /
