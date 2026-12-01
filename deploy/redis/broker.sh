#!/bin/sh
# Điểm vào của redis-broker (NHA-47): dựng tệp ACL từ biến môi trường rồi chạy redis-server qua entrypoint của ảnh.
#
# Hai người dùng: `default` (api/worker/beat/migrate/bake — mọi quyền, mật khẩu REDIS_APP_PASSWORD) và `ml` (mật
# khẩu REDIS_ML_PASSWORD, quyền ở /deploy/redis/ml.acl). `default` không mật khẩu thì `ml` chỉ cần nối không AUTH là
# thành `default`, nên cả hai mật khẩu bắt buộc và phải khác nhau. Mật khẩu nằm trong URL Redis
# (REDIS_BROKER_URL, REDIS_ML_BROKER_URL) nên chỉ nhận ký tự không cần mã hoá URL. Tệp ACL ghi vào /tmp (quyền 600,
# chủ redis), không đưa vào dòng lệnh redis-server (`docker top` đọc được dòng lệnh).
# Mã thoát: 1 khi biến thiếu/sai, hay còn mật khẩu mẫu change-me-* ở staging/production (như minio-init, NHA-41).
set -eu

acl_file="/tmp/users.acl"
rules_file="/deploy/redis/ml.acl"

# Từ chối mật khẩu rỗng, có ký tự phải mã hoá URL, hay còn giá trị mẫu ở staging/production.
check_password() {
  case "$2" in
    "" | *[!A-Za-z0-9._~-]*)
      echo "redis-broker: $1 rỗng hay có ký tự ngoài [A-Za-z0-9._~-] (mật khẩu nằm trong URL Redis)" >&2
      exit 1
      ;;
  esac
  case "${APP_ENV:-}:$2" in
    staging:change-me* | production:change-me*)
      echo "redis-broker: $1 là mật khẩu mẫu change-me-*: không nhận ở ${APP_ENV}" >&2
      exit 1
      ;;
  esac
}

check_password REDIS_APP_PASSWORD "${REDIS_APP_PASSWORD:-}"
check_password REDIS_ML_PASSWORD "${REDIS_ML_PASSWORD:-}"
if [ "${REDIS_APP_PASSWORD}" = "${REDIS_ML_PASSWORD}" ]; then
  echo "redis-broker: REDIS_APP_PASSWORD và REDIS_ML_PASSWORD phải khác nhau" >&2
  exit 1
fi

rules="$(grep -v -e '^#' -e '^[[:space:]]*$' "${rules_file}" | tr '\n' ' ')"
umask 077
printf 'user default on >%s ~* &* +@all\nuser ml on >%s %s\n' \
  "${REDIS_APP_PASSWORD}" "${REDIS_ML_PASSWORD}" "${rules}" >"${acl_file}"
chown redis:redis "${acl_file}"
exec docker-entrypoint.sh redis-server "$@" --aclfile "${acl_file}"
