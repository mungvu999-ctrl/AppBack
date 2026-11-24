#!/usr/bin/env bash
# Nạp trọng số đã huấn luyện vào registry khi triển khai (K-40), qua đúng API quản trị sẵn có:
# POST /api/admin/ml/model-versions (N26) -> chờ đánh giá `completed` -> PUT .../active (N24).
# Cách gọi: seed_models.sh [--check] [<manifest.json>]   (mặc định deploy/models/manifest.json).
#
# - Manifest rỗng (`"models": []`, mặc định) = không làm gì, thoát 0: dùng trọng số ghim trong ảnh `ml`.
# - Idempotent: bản cùng họ + sha256 đã có trong registry thì không tải, không tải lên; đã active thì không PUT.
# - Kiểm sha256 của tệp tải về TRƯỚC khi tải lên; lệch -> thoát 1, không ghi gì lên registry.
# - Bản `failed` đánh giá, hay hết hạn chờ -> thoát 1, KHÔNG kích hoạt (không nửa vời). Lùi = PUT active về bản cũ.
# - `--check`: chỉ đọc. Mỗi model `"active": true` phải đang là bản active của họ, đúng sha256; thiếu/lệch -> thoát 1.
# Môi trường: APPBACK_ADMIN_TOKEN (token quản trị; hoặc dòng cùng tên trong appback.env), APPBACK_BASE_URL (mặc định
# của lib.sh), APPBACK_MODEL_SOURCE_BASE (gốc URL cho `source` tương đối), SEED_EVAL_TIMEOUT_S (600), SEED_POLL_S (5).
# Token chỉ đi qua tệp header 600 trong thư mục tạm, không bao giờ vào đối số lệnh hay log.
# Đọc manifest bằng bash thuần (không jq/python3 - NO-189): MỖI model trên MỘT dòng, nhãn không chứa `"` hay `\`
# (test_seed_models.py chốt cả hai). Mã thoát: 0 đạt; 1 hỏng; 2 đối số/môi trường sai.
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" >/dev/null 2>&1 && pwd)"
# shellcheck source=deploy/scripts/lib.sh
source "$SCRIPT_DIR/lib.sh"

check_only=0
if [[ "${1:-}" == "--check" ]]; then
  check_only=1
  shift
fi
manifest="${1:-$SCRIPT_DIR/../models/manifest.json}"
: "${SEED_EVAL_TIMEOUT_S:=600}"
: "${SEED_POLL_S:=5}"

if [[ ! -f "$manifest" ]]; then
  echo "lỗi: không có manifest $manifest" >&2
  exit 2
fi

# Một khoá chuỗi hoặc bool của một dòng model: json_field <dòng> <khoá>.
json_field() {
  local out
  out="$(printf '%s' "$1" | sed -n "s/.*\"$2\": *\"\([^\"]*\)\".*/\1/p")"
  if [[ -z "$out" ]]; then
    out="$(printf '%s' "$1" | sed -n "s/.*\"$2\": *\(true\|false\).*/\1/p")"
  fi
  printf '%s' "$out"
}

mapfile -t model_lines < <(grep -E '^[[:space:]]*\{.*"family"' "$manifest" || true)
if (( ${#model_lines[@]} == 0 )); then
  echo "manifest không có model - dùng trọng số ghim trong ảnh ml"
  exit 0
fi

token="${APPBACK_ADMIN_TOKEN:-$(env_file_value APPBACK_ADMIN_TOKEN)}"
if [[ -z "$token" ]]; then
  echo "lỗi: thiếu APPBACK_ADMIN_TOKEN (token quản trị để gọi /api/admin/ml)" >&2
  exit 2
fi

work_dir="$(mktemp -d)"
trap 'rm -rf "$work_dir"' EXIT
header_file="$work_dir/auth.hdr"
( umask 077; printf 'Authorization: Bearer %s\n' "$token" > "$header_file" )
unset token
api="${APPBACK_BASE_URL%/}/api/admin/ml"

fail() {
  echo "lỗi: $*" >&2
  exit 1
}

# api_call <phương thức> <đường dẫn> [curl-arg...]: thân vào $work_dir/body, in mã HTTP.
api_call() {
  local method="$1" path="$2"
  shift 2
  curl -sS --max-time 120 -X "$method" -H "@$header_file" -o "$work_dir/body" -w '%{http_code}' "$@" "$api$path" || echo "000"
}

# Tách mảng JSON thành từng object một dòng (ranh giới `},{`), giữ dòng chứa $1.
objects_with() {
  sed 's/}, *{/}\n{/g' "$work_dir/body" | grep -E -- "$1" || true
}

# Giá trị chuỗi của một khoá trong một object JSON: str_in <dòng> <khoá>.
str_in() {
  printf '%s' "$1" | sed -n "s/.*\"$2\": *\"\([^\"]*\)\".*/\1/p" | head -n 1
}

# version_of <họ> <sha256>: in "<id> <evaluationStatus>" của bản cùng họ + sha, rỗng nếu chưa có.
version_of() {
  local code line
  code="$(api_call GET "/model-versions?family=$1&limit=200")"
  [[ "$code" == "200" ]] || fail "GET model-versions họ $1 trả mã $code"
  line="$(objects_with "\"checksumSha256\": *\"$2\"" | head -n 1)"
  [[ -n "$line" ]] || return 0
  printf '%s %s' "$(str_in "$line" id)" "$(str_in "$line" evaluationStatus)"
}

# active_of <họ>: in "<activeVersionId hoặc -> <revision>" của họ.
active_of() {
  local code line active rev
  code="$(api_call GET "/model-families")"
  [[ "$code" == "200" ]] || fail "GET model-families trả mã $code"
  line="$(objects_with "\"family\": *\"$1\"" | head -n 1)"
  [[ -n "$line" ]] || fail "registry không có họ $1"
  active="$(str_in "$line" activeVersionId)"
  rev="$(printf '%s' "$line" | sed -n 's/.*"revision": *\([0-9][0-9]*\).*/\1/p' | head -n 1)"
  [[ -n "$rev" ]] || fail "họ $1 không có revision"
  printf '%s %s' "${active:--}" "$rev"
}

# Lấy tệp theo `source` (URL, file://, hay tương đối so với APPBACK_MODEL_SOURCE_BASE) vào $2.
fetch_weights() {
  local source="$1" dest="$2"
  if [[ "$source" != *://* ]]; then
    [[ -n "${APPBACK_MODEL_SOURCE_BASE:-}" ]] || fail "source '$source' tương đối nhưng thiếu APPBACK_MODEL_SOURCE_BASE"
    source="${APPBACK_MODEL_SOURCE_BASE%/}/$source"
  fi
  curl -fsS --max-time 1800 -o "$dest" "$source" || fail "không tải được trọng số từ $source"
}

# wait_completed <id>: chờ đánh giá xong; `failed` hay quá hạn -> hỏng, không kích hoạt.
wait_completed() {
  local deadline code status
  deadline=$(( $(date +%s) + SEED_EVAL_TIMEOUT_S ))
  while :; do
    code="$(api_call GET "/model-versions/$1")"
    [[ "$code" == "200" ]] || fail "GET model-versions/$1 trả mã $code"
    status="$(str_in "$(cat "$work_dir/body")" evaluationStatus)"
    case "$status" in
      completed) return 0 ;;
      failed) fail "đánh giá bản $1 hỏng - không kích hoạt (chạy admin_ml_registry.cli reevaluate $1 rồi seed lại)" ;;
    esac
    (( $(date +%s) < deadline )) || fail "hết ${SEED_EVAL_TIMEOUT_S}s chờ đánh giá bản $1 (đang $status) - không kích hoạt"
    sleep "$SEED_POLL_S"
  done
}

problems=0
for line in "${model_lines[@]}"; do
  family="$(json_field "$line" family)"
  label="$(json_field "$line" label)"
  sha="$(json_field "$line" sha256)"
  format="$(json_field "$line" weightsFormat)"
  source="$(json_field "$line" source)"
  want_active="$(json_field "$line" active)"
  case "$family" in
    wallSegmentation | openingAndFurnitureDetection | dimensionReading) ;;
    *) fail "manifest: họ lạ '$family'" ;;
  esac
  [[ "$sha" =~ ^[0-9a-f]{64}$ ]] || fail "manifest: sha256 sai mẫu ở '$label'"
  [[ -n "$label" && -n "$source" ]] || fail "manifest: thiếu label/source ở họ $family"
  [[ "$format" == "onnx" || "$format" == "safetensors" ]] || fail "manifest: weightsFormat sai ở '$label'"
  [[ "$want_active" != "true" || "$format" == "onnx" ]] || fail "manifest: '$label' active nhưng không phải onnx"

  if (( check_only )); then
    [[ "$want_active" == "true" ]] || continue
    read -r active _ <<< "$(active_of "$family")"
    read -r found _ <<< "$(version_of "$family" "$sha")"
    if [[ -z "${found:-}" ]]; then
      echo "THIẾU $family '$label': registry chưa có bản sha256 $sha"
      problems=1
    elif [[ "$active" != "$found" ]]; then
      echo "LỆCH $family '$label': active là $active, manifest cần $found"
      problems=1
    else
      echo "đạt $family '$label' ($found)"
    fi
    continue
  fi

  read -r id status <<< "$(version_of "$family" "$sha")"
  if [[ -z "${id:-}" ]]; then
    file="$work_dir/weights.$format"
    fetch_weights "$source" "$file"
    got="$(sha256sum "$file" | cut -d' ' -f1)"
    [[ "$got" == "$sha" ]] || fail "sha256 tệp tải về của '$label' là $got, manifest ghi $sha - không tải lên"
    meta="{\"checksumSha256\":\"$sha\",\"family\":\"$family\",\"label\":\"$label\",\"weightsFormat\":\"$format\"}"
    code="$(api_call POST /model-versions -F "metadata=$meta;type=application/json" -F "weights=@$file;type=application/octet-stream")"
    [[ "$code" == "201" ]] || fail "POST model-versions '$label' trả mã $code: $(head -c 300 "$work_dir/body")"
    id="$(str_in "$(cat "$work_dir/body")" id)"
    [[ -n "$id" ]] || fail "POST model-versions '$label' không trả id"
    rm -f "$file"
    echo "đã tải lên '$label' -> $id"
  elif [[ "$status" == "failed" ]]; then
    fail "bản $id ('$label') đã có nhưng đánh giá hỏng - không kích hoạt"
  fi
  wait_completed "$id"
  if [[ "$want_active" != "true" ]]; then
    echo "đạt $family '$label' ($id) - không kích hoạt (manifest không đặt active)"
    continue
  fi
  read -r active rev <<< "$(active_of "$family")"
  if [[ "$active" == "$id" ]]; then
    echo "đạt $family '$label' ($id) - đã active, không ghi"
    continue
  fi
  code="$(api_call PUT "/model-families/$family/active" -H 'Content-Type: application/json' \
    --data "{\"baseVersion\":$rev,\"body\":{\"versionId\":\"$id\"}}")"
  [[ "$code" == "200" ]] || fail "PUT $family/active trả mã $code: $(head -c 300 "$work_dir/body")"
  echo "đã kích hoạt $family '$label' ($id), trước đó $active"
done
exit "$problems"
