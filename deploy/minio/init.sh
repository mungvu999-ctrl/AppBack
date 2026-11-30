#!/bin/sh
# Khởi tạo MinIO cho dev/ci/prod: bucket, người dùng và chính sách riêng của app
# (api/worker/beat/migrate — "khoá chung", không phải root) và ml.
# Idempotent — chạy lại nhiều lần không lỗi (kiểm chạy thật B0-08 #3).
# Ảnh minio/mc: sh = bash 5.1.8, không sed/grep/awk (đo thật 2026-09-22) — dùng
# ${var//…} của bash để thay giữ chỗ bucket trong *-policy.json.
set -eu

alias_name="local"

# Thay __BUCKET__ trong một mẫu chính sách (app-policy.json/ml-policy.json —
# hai mẫu đều là giữ chỗ, không phải chính sách MinIO đọc trực tiếp, review
# 2026-09-22 #9) bằng bucket thật, ghi ra /tmp. Dùng chung cho cả hai chính
# sách — không chép tay mã sinh hai lần (F3).
render_policy() {
  template="$1"
  dest="$2"
  content="$(cat "${template}")"
  printf '%s' "${content//__BUCKET__/${S3_BUCKET}}" >"${dest}"
}

# Gắn một chính sách vào user nếu chưa gắn (mc admin policy attach lỗi nếu gọi
# lại khi chính sách đã gắn — idempotent).
attach_policy_if_missing() {
  policy_name="$1"
  user="$2"
  attached="$(mc admin policy entities "${alias_name}" --user "${user}" 2>/dev/null || true)"
  case "${attached}" in
    *"${policy_name}"*) ;;
    *) mc admin policy attach "${alias_name}" "${policy_name}" --user "${user}" ;;
  esac
}

# In từng dòng một access key đang được gắn chính sách "$1".
#
# Ảnh minio/mc không có grep/sed/awk (đo thật 2026-09-22) nên phải tự đọc theo
# trạng thái. Định dạng đo thật của `mc admin policy entities --policy <p>`
# (mc RELEASE.2025-08-13, 2026-09-24) — không có mã màu, thụt bằng dấu cách:
#   Query time: 2026-09-24T04:15:19Z
#   Policy -> Entity Mappings:
#     Policy: app-policy
#       User Mappings:
#         newkeybbb
#         oldkeyaaa
# Chính sách chưa gắn ai thì lệnh chỉ in dòng "Query time:" và vẫn thoát 0.
#
# `mc` lỗi hoặc đầu ra mất mốc "Query time:" (đổi định dạng) thì trả 1 — danh sách rỗng
# do lỗi KHÔNG được hiểu là "không còn ai" (NO-199, hỏng ngầm theo hướng mở). Không dùng
# ống: `sh` POSIX không có pipefail nên mã thoát của mc sẽ bị nuốt.
users_with_policy() {
  entities_out="$(mc admin policy entities "${alias_name}" --policy "$1")" || return 1
  case "${entities_out}" in
    *"Query time:"*) ;;
    *)
      echo "minio-init: đầu ra mc admin policy entities không nhận ra — không thu hồi được khoá cũ" >&2
      return 1
      ;;
  esac
  printf '%s
' "${entities_out}" | {
    in_users=0
    while IFS= read -r line; do
      trimmed="${line#"${line%%[![:space:]]*}"}"
      case "${trimmed}" in
        "User Mappings:") in_users=1 ;;
        "" | "Query time:"* | "Policy:"* | *"Mappings:") in_users=0 ;;
        *) if [ "${in_users}" = 1 ]; then printf '%s\n' "${trimmed}"; fi ;;
      esac
    done
  }
}

# Gỡ mọi user còn giữ chính sách "$1" mà không phải access key hiện tại "$2".
#
# Xoay khoá (đổi S3_ACCESS_KEY / S3_ML_ACCESS_KEY) chỉ TẠO danh tính mới; danh
# tính cũ vẫn giữ nguyên chính sách và secret cũ vẫn đọc/ghi được bucket, tức là
# đổi khoá không thu hồi được gì (NO-096). `mc admin user remove` xoá cả danh
# tính lẫn mọi gắn kết chính sách của nó. Root (MINIO_ROOT_USER) không phải user
# IAM nên không bao giờ xuất hiện trong danh sách này.
revoke_stale_users() {
  policy_name="$1"
  keep="$2"
  stale_candidates="$(users_with_policy "${policy_name}")" || exit 1
  for user in ${stale_candidates}; do
    if [ "${user}" != "${keep}" ]; then
      mc admin user remove "${alias_name}" "${user}"
    fi
  done
}

# Khoá gốc còn giá trị mẫu `change-me…` của env.example: từ chối ở staging/production, như
# `S3_*`/`SECRET_KEY` (NHA-41) — vhost MinIO công khai nhận mọi GET đã ký bằng khoá này.
case "${APP_ENV:-}" in
  staging | production)
    for value in "${MINIO_ROOT_USER}" "${MINIO_ROOT_PASSWORD}"; do
      case "${value}" in
        change-me*)
          echo "minio-init: MINIO_ROOT_USER/MINIO_ROOT_PASSWORD là khoá mẫu change-me-*: không nhận ở ${APP_ENV}" >&2
          exit 1
          ;;
      esac
    done
    ;;
esac

mc alias set "${alias_name}" "${S3_ENDPOINT}" "${MINIO_ROOT_USER}" "${MINIO_ROOT_PASSWORD}"

mc mb --ignore-existing "${alias_name}/${S3_BUCKET}"

# MinIO ghi đè secret của user đã có (đo thật): gọi vô điều kiện để xoay khoá
# luôn có hiệu lực — nhánh kiểm-tồn-tại-rồi-bỏ-qua khiến đổi secret không bao
# giờ áp dụng (review 2026-09-22 #8; áp dụng như nhau cho khoá app, F3).
mc admin user add "${alias_name}" "${S3_ACCESS_KEY}" "${S3_SECRET_KEY}"
mc admin user add "${alias_name}" "${S3_ML_ACCESS_KEY}" "${S3_ML_SECRET_KEY}"

render_policy "/deploy/minio/app-policy.json" "/tmp/app-policy.json"
mc admin policy create "${alias_name}" app-policy "/tmp/app-policy.json"
attach_policy_if_missing app-policy "${S3_ACCESS_KEY}"
revoke_stale_users app-policy "${S3_ACCESS_KEY}"

render_policy "/deploy/minio/ml-policy.json" "/tmp/ml-policy.json"
mc admin policy create "${alias_name}" ml-policy "/tmp/ml-policy.json"
attach_policy_if_missing ml-policy "${S3_ML_ACCESS_KEY}"
revoke_stale_users ml-policy "${S3_ML_ACCESS_KEY}"

echo "minio-init: xong (bucket=${S3_BUCKET}, user_app=${S3_ACCESS_KEY}, user_ml=${S3_ML_ACCESS_KEY})"
