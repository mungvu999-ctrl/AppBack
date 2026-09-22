#!/usr/bin/env bash
# Chép nội dung $1 vào $2, bỏ .git, .cache, node_modules, __pycache__, .mypy_cache,
# .ruff_cache, .pytest_cache ở mọi cấp (đúng danh sách .gitignore, không cần cho cổng —
# BE-00 §12 chỉ đọc mã đã chuẩn hoá trong /tmp/w). Tách khỏi in_container.sh để test
# không cần dựng container (FIX-072 §2 mục 2 — cp chiếm phần lớn thời gian khởi động
# vì bind mount Windows chậm với nhiều file nhỏ, đo trong .cache cũ).
set -euo pipefail

src="$1"
dest="$2"
mkdir -p "$dest"
tar -C "$src" \
  --exclude=.git --exclude=.cache --exclude=node_modules --exclude=__pycache__ \
  --exclude=.mypy_cache --exclude=.ruff_cache --exclude=.pytest_cache \
  -cf - . | tar -C "$dest" -xf -
