#!/usr/bin/env bash
# Copyright (c) 2026 Cooper81 - MIT License
# Exit 0 when the hub backend answers on /api/health (waits up to 30 s).
PORT="${1:-8080}"
for _ in $(seq 30); do
  curl -fs "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1 && exit 0
  sleep 1
done
exit 1
