#!/usr/bin/env bash
# Lệnh cổng thật trên máy Windows (Git Bash). "just verify" trong mọi tài
# liệu nghĩa là `bash tools/verify/run.sh verify`. BE-01 [6]A.
#
# Việc: verify [--steps 1,2,4] [--full] | lock | openapi | merge-heads <tên> | shell | gc
set -euo pipefail
export MSYS_NO_PATHCONV=1

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
cd "$REPO_ROOT"

win_path() {
  if [[ "$(uname -s)" == MINGW* ]]; then
    (cd "$1" && pwd -W)
  else
    (cd "$1" && pwd)
  fi
}

VERIFY_TASK="${1:-verify}"
shift || true

# ---------------------------------------------------------------------------
# Chuẩn bị chung (verify, openapi, merge-heads, shell dùng chung — [2])
# ---------------------------------------------------------------------------

: "${VERIFY_NAME:=$(basename "$REPO_ROOT")}"
VERIFY_NAME="$(printf '%s' "$VERIFY_NAME" | tr '[:upper:]' '[:lower:]' | tr -c 'a-z0-9_-' '-')"
export VERIFY_NAME

if [[ -n "${VERIFY_BRANCH:-}" ]]; then
  case "$VERIFY_BRANCH" in
    integration|worker) ;;
    *) echo "VERIFY_BRANCH='$VERIFY_BRANCH' không hợp lệ (integration|worker)" >&2; exit 1 ;;
  esac
else
  current_branch="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "")"
  if [[ "$current_branch" == "main" ]]; then
    VERIFY_BRANCH="integration"
  else
    VERIFY_BRANCH="worker"
  fi
fi
export VERIFY_BRANCH

merge_base="$(git merge-base HEAD main 2>/dev/null || git rev-parse HEAD)"
# --no-renames (review #3): `git diff --name-only` mặc định dò đổi tên và chỉ in đường đích — đơn
# vị nguồn (và mọi đơn vị import đường cũ) sẽ không vào `affected()`, thu hẹp sai tập test.
VERIFY_CHANGED="$(
  { git diff --name-only --no-renames "$merge_base" 2>/dev/null; git ls-files --others --exclude-standard; } \
    | sort -u
)"
export VERIFY_CHANGED

CACHE_DIR="$REPO_ROOT/.cache"
mkdir -p "$CACHE_DIR"

# Số log cổng tối đa trong .cache/src-out/verify sau một lượt, tính cả log của lượt đó: 20 lượt ≈ 0,5 MB lượt
# đạt, đủ so lượt đỏ với vài lượt trước nó; log cần giữ lâu hơn thì chép ra ngoài (NO-090).
VERIFY_LOG_KEEP=20

# AppFront @ APPFRONT_SHA — ENV §2 bước 3. Chưa có file SHA → thư mục rỗng.
APPFRONT_SHA_FILE="$REPO_ROOT/tools/contract/APPFRONT_SHA"
if [[ -f "$APPFRONT_SHA_FILE" ]]; then
  sha="$(tr -d '[:space:]' < "$APPFRONT_SHA_FILE")"
  appfront_cache="$CACHE_DIR/appfront/$sha"
  if [[ ! -d "$appfront_cache" ]]; then
    tmp_dir="$(mktemp -d)"
    git -c core.autocrlf=false -c core.eol=lf -C "${APPFRONT_REPO:-F:/AppFront}" archive "$sha" src package.json \
      | tar -x -C "$tmp_dir"
    mkdir -p "$(dirname "$appfront_cache")"
    mv "$tmp_dir" "$appfront_cache"
  fi
  VERIFY_APPFRONT_DIR="$(win_path "$appfront_cache")"
else
  empty_dir="$CACHE_DIR/appfront-empty"
  mkdir -p "$empty_dir"
  VERIFY_APPFRONT_DIR="$(win_path "$empty_dir")"
fi
export VERIFY_APPFRONT_DIR

mkdir -p "$REPO_ROOT/contract-samples"
VERIFY_SRC_DIR="$(win_path "$REPO_ROOT")"
VERIFY_CONTRACT_SAMPLES_DIR="$(win_path "$REPO_ROOT/contract-samples")"
export VERIFY_SRC_DIR VERIFY_CONTRACT_SAMPLES_DIR

# Băm nội dung Dockerfile: gắn với image, không phải với project theo VERIFY_NAME → một image
# `appback-verify:<băm>` dùng chung mọi worktree (NO-108, cùng chủ đề với volume dùng chung dưới
# đây); còn nguyên trên máy thì bỏ qua `build`, đổi Dockerfile thì băm đổi nên build lại đúng lúc.
VERIFY_DOCKERFILE_SHA="$(sha256sum "$REPO_ROOT/deploy/docker/verify.Dockerfile" | cut -c1-16)"
export VERIFY_DOCKERFILE_SHA

COMPOSE=(docker compose -p "appback-verify-$VERIFY_NAME" -f "$VERIFY_SRC_DIR/deploy/compose/verify.yml")

# Review #4: volume `appback-work` khai `external: true` trong verify.yml — compose không tự tạo,
# không tiền tố theo project, không bị cuốn theo `down -v` của một worktree khác. `docker volume
# create` idempotent (không lỗi khi đã có) nên tạo trước mọi lượt, không cần kiểm tồn tại riêng.
docker volume create appback-work >/dev/null

run_container() {
  if ! docker image inspect "appback-verify:$VERIFY_DOCKERFILE_SHA" >/dev/null 2>&1; then
    "${COMPOSE[@]}" build
  fi
  "${COMPOSE[@]}" run --rm "$@"
}

# ---------------------------------------------------------------------------
case "$VERIFY_TASK" in
  verify)
    # Log cổng ra host (NO-080): container tự xoá khi thoát, output chỉ đi qua client compose — shell
    # bọc bị cắt là mất bảng, file này thì còn. steps.py ghi song song stdout, không thay stdout.
    log_dir="$CACHE_DIR/src-out/verify"
    mkdir -p "$log_dir"
    # Trần log (NO-090): mỗi lượt một file, không dọn thì checkout sống lâu dồn mãi (in_container.sh còn chép
    # cả .cache mỗi lượt). Giữ VERIFY_LOG_KEEP - 1 log mới nhất (mtime) trước khi lượt này tạo log của nó.
    # Dọn là việc phụ (NO-092): log cũ đang bị giữ trên Windows ("Device or resource busy") làm `rm` hỏng,
    # file biến mất giữa lúc `find` đọc thư mục làm `find` hỏng — cảnh báo rồi vẫn chạy cổng.
    { find "$log_dir" -maxdepth 1 -type f -name '*.log' -printf '%T@\t%p\n' \
        | sort -rn | tail -n +"$VERIFY_LOG_KEEP" | cut -f2- | xargs -r -d '\n' rm --; } \
      || echo "dọn log cổng cũ hỏng — bỏ qua, cổng vẫn chạy" >&2
    log_name="$(date -u +%Y%m%dT%H%M%SZ)-$(git rev-parse --short=12 HEAD).log"
    echo "log cổng: $(win_path "$log_dir")/$log_name"
    # --full: chạy hết case (không chỉ vùng bị chạm) — dịch thành VERIFY_SCOPE=full cho container,
    # không chuyển tiếp làm đối số dòng lệnh (tools.verify.steps không biết --full). Không có cờ và
    # người gọi chưa tự đặt VERIFY_SCOPE thì để trống — FIX-071 tự suy mặc định theo vùng bị chạm.
    args=()
    for a in "$@"; do
      if [[ "$a" == "--full" ]]; then
        VERIFY_SCOPE=full
      else
        args+=("$a")
      fi
    done
    if [[ -n "${VERIFY_SCOPE:-}" ]]; then
      export VERIFY_SCOPE
    fi
    run_container -v "$(win_path "$log_dir"):/src-out/verify" -e "VERIFY_LOG_FILE=/src-out/verify/$log_name" \
      verify verify "${args[@]}"
    ;;

  lock)
    out_dir="$CACHE_DIR/src-out/lock"
    mkdir -p "$out_dir"
    run_container -v "$(win_path "$out_dir"):/src-out/lock" verify lock "$@"
    cp "$out_dir/uv.lock" "$REPO_ROOT/uv.lock"
    echo "đã chép $out_dir/uv.lock -> $REPO_ROOT/uv.lock"
    ;;

  openapi)
    out_dir="$CACHE_DIR/src-out/openapi"
    mkdir -p "$out_dir"
    run_container -v "$(win_path "$out_dir"):/src-out/openapi" verify openapi "$@"
    echo "Xong. Chép kết quả:  cp $out_dir/openapi.json $REPO_ROOT/openapi.json"
    ;;

  merge-heads)
    name="${1:-}"
    if [[ -z "$name" ]]; then
      echo "merge-heads cần <tên> (r<yyyymmdd>_merge_w<nn>_<k>)" >&2
      exit 1
    fi
    out_dir="$CACHE_DIR/src-out/merge-heads"
    mkdir -p "$out_dir"
    run_container -v "$(win_path "$out_dir"):/src-out/merge-heads" verify merge-heads "$name"
    echo "Xong. Chép revision mới:  cp $out_dir/*.py $REPO_ROOT/packages/db/migrations/versions/"
    ;;

  shell)
    # có TTY → bash tương tác; không có (vd `run.sh shell <<< 'lệnh'`) → đọc lệnh từ stdin
    if [[ -t 0 ]]; then tty_flag=-it; else tty_flag=-T; fi
    run_container "$tty_flag" verify shell
    ;;

  gc)
    # NO-101: `_-\n` bị hiểu là khoảng ký tự _→\n (ngược thứ tự, tr hỏng) — đưa `-` về cuối, cùng
    # mẫu với chuẩn hoá VERIFY_NAME ở trên. `git -C "$REPO_ROOT"` (đường Unix) cũng hỏng dưới
    # MSYS_NO_PATHCONV=1 (git.exe không tự đổi `/c/...` → `C:/...`): dùng cwd (đã `cd` ở trên).
    valid_names="$(
      git worktree list --porcelain 2>/dev/null \
        | awk '/^worktree /{print $2}' \
        | xargs -n1 -r basename \
        | tr '[:upper:]' '[:lower:]' | tr -c 'a-z0-9_\n-' '-' \
        | paste -sd, -
    )"
    VERIFY_VALID_NAMES="$valid_names" run_container -e VERIFY_VALID_NAMES="$valid_names" verify gc
    ;;

  *)
    echo "việc lạ: $VERIFY_TASK (verify|lock|openapi|merge-heads|shell|gc)" >&2
    exit 1
    ;;
esac
