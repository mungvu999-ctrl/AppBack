"""Test tĩnh cho `deploy/compose/env.example` (prompt [2]/[8])."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from deploy.tests.compose_reader import resolve_all_services
from deploy.tests.support import require_path

# Nguyên văn danh sách biến của prompt B0-08 [2] — nguồn đúng sai duy nhất.
_REQUIRED_VARS = (
    "APP_ENV",
    "PUBLIC_BASE_URL",
    "SECRET_KEY",
    "DATABASE_URL",
    "REDIS_BROKER_URL",
    "REDIS_CACHE_URL",
    "STORAGE_BACKEND",
    "S3_ENDPOINT",
    "S3_PUBLIC_ENDPOINT",
    "S3_BUCKET",
    "S3_ACCESS_KEY",
    "S3_SECRET_KEY",
    "S3_REGION",
    "S3_ML_ACCESS_KEY",
    "S3_ML_SECRET_KEY",
    "MAIL_BACKEND",
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_STARTTLS",
    "SMTP_USERNAME",
    "SMTP_PASSWORD",
    "MAIL_FROM",
    "SMTP_TIMEOUT_S",
    "FORWARDED_ALLOW_IPS",
    "ML_DEVICE",
    "IMAGE_REGISTRY",
    "IMAGE_TAG",
    "WORKER_CONCURRENCY",
    "WORKER_MEM_LIMIT",
    "ML_MEM_LIMIT",
)

_PLACEHOLDER_VALUES = {"", "change-me", "changeme", "CHANGE_ME"}
_SECRET_LOOKING_RE = re.compile(r"[A-Za-z0-9+/_-]{20,}")
_AWS_KEY_RE = re.compile(r"AKIA[0-9A-Z]{16}")


def _load_env_lines(relative: str = "deploy/compose/env.example") -> dict[str, str]:
    """Nạp tệp mẫu `relative` thành `{tên: giá trị}`, bỏ dòng trống/comment (`#`)."""
    path = require_path(relative)
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        key, sep, value = stripped.partition("=")
        assert sep, f"{relative}: dòng {line!r} không đúng dạng KEY=VALUE"
        values[key.strip()] = value.strip()
    return values


def test_env_example_has_every_required_variable() -> None:
    """Đủ mọi biến ở prompt [2] — thiếu một biến là hỏng bước 5."""
    values = _load_env_lines()
    missing = [name for name in _REQUIRED_VARS if name not in values]
    assert not missing, f"env.example thiếu biến: {missing}"


def test_env_example_no_value_looks_like_a_real_secret() -> None:
    """Không giá trị nào trông như bí mật thật: chuỗi base64/hex liên tục ≥ 20 ký tự,
    khoá AWS `AKIA…`, khối `-----BEGIN`; giữ chỗ (`change-me`, rỗng, hay `change-me-…`
    có hậu tố mô tả như `change-me-32-bytes-minimum-please`) và đường dẫn tuyệt đối
    (`/var/lib/...`, không phải bí mật) thì được (K cấm bí mật trong `env.example`)."""
    values = _load_env_lines()
    for name, raw in values.items():
        value = raw.strip("\"'")
        if value in _PLACEHOLDER_VALUES or value.lower().startswith("change-me") or value.startswith("/"):
            continue
        assert "-----BEGIN" not in value, f"{name}: chứa khối khoá PEM"
        assert not _AWS_KEY_RE.search(value), f"{name}: trông như AWS access key id thật"
        long_run = _SECRET_LOOKING_RE.search(value)
        assert not long_run, f"{name}: giá trị {value!r} trông như bí mật thật (chuỗi dài liên tục)"


_APP_ENV_ADDED_VARS = (
    "CELERY_VISIBILITY_TIMEOUT_S",
    "TASK_TIME_LIMIT_S",
    "TASK_SOFT_TIME_LIMIT_S",
    "TASK_RETRY_BACKOFF_S",
    "STREAM_MAXLEN",
)


def test_env_example_has_celery_task_stream_vars_from_app_env() -> None:
    """NO-021 phần còn lại (review 2026-09-22 #10): các biến tinh chỉnh Celery/task/
    stream đi qua `&app-env` (`base.yml`) phải khai ở đây kèm comment, đúng mặc định
    của `packages/messaging/settings.py`."""
    raw = require_path("deploy/compose/env.example").read_text(encoding="utf-8")
    assert "# --- Celery" in raw, "env.example: thiếu comment cho nhóm biến Celery/task/stream"
    values = _load_env_lines()
    missing = [name for name in _APP_ENV_ADDED_VARS if name not in values]
    assert not missing, f"env.example thiếu biến: {missing}"
    assert values["CELERY_VISIBILITY_TIMEOUT_S"] == "7200"
    assert values["TASK_TIME_LIMIT_S"] == "3600"
    assert values["TASK_SOFT_TIME_LIMIT_S"] == "3300"
    assert values["TASK_RETRY_BACKOFF_S"] == "10,60,300"
    assert values["STREAM_MAXLEN"] == "1000"


_DISTINCT_SECRET_VARS = (
    "MINIO_ROOT_USER",
    "MINIO_ROOT_PASSWORD",
    "S3_ACCESS_KEY",
    "S3_SECRET_KEY",
    "S3_ML_ACCESS_KEY",
    "S3_ML_SECRET_KEY",
    "POSTGRES_PASSWORD",
    "SECRET_KEY",
    "REDIS_APP_PASSWORD",
    "REDIS_ML_PASSWORD",
)


def test_env_example_secrets_use_distinct_placeholders() -> None:
    """Mọi khoá/mật khẩu có placeholder RIÊNG (review 2026-09-22 #15, OPS-02 ·
    R-34): sao `env.example` nguyên xi trước đây làm `S3_ML_ACCESS_KEY` trùng
    `MINIO_ROOT_USER` (cùng `change-me`) → MinIO từ chối tạo user, `minio-init`
    thoát khác 0, `api`/`worker`/`ml` đứng chờ mãi (`service_completed_successfully`).
    Chỉ cấm bí mật thật (K), placeholder khác nhau vẫn là placeholder."""
    values = _load_env_lines()
    seen: dict[str, str] = {}
    for name in _DISTINCT_SECRET_VARS:
        value = values[name].strip("\"'")
        collision = seen.get(value)
        assert collision is None, f"{name} và {collision} dùng chung placeholder {value!r} — phải khác nhau"
        seen[value] = name


def test_env_example_redis_urls_embed_their_acl_passwords() -> None:
    """NHA-47: `REDIS_BROKER_URL` đăng nhập `default` bằng `REDIS_APP_PASSWORD`, `REDIS_ML_BROKER_URL` đăng nhập
    `ml` bằng `REDIS_ML_PASSWORD` — lệch là api/worker hay ml bị redis-broker từ chối ngay lần nối đầu."""
    values = _load_env_lines()
    app = urlsplit(values["REDIS_BROKER_URL"])
    ml = urlsplit(values["REDIS_ML_BROKER_URL"])
    assert (app.username or "", app.password) == ("", values["REDIS_APP_PASSWORD"])
    assert (ml.username, ml.password) == ("ml", values["REDIS_ML_PASSWORD"])
    assert (app.hostname, app.path) == (ml.hostname, ml.path) == ("redis-broker", "/0")


def test_env_example_worker_and_ml_default_sizes() -> None:
    """`WORKER_CONCURRENCY=2`, `WORKER_MEM_LIMIT=3g`, `ML_MEM_LIMIT=8g` (mặc định
    dùng lại trong `${…:-…}` của compose)."""
    values = _load_env_lines()
    assert values["WORKER_CONCURRENCY"].strip("\"'") == "2"
    assert values["WORKER_MEM_LIMIT"].strip("\"'") == "3g"
    assert values["ML_MEM_LIMIT"].strip("\"'") == "8g"


_MAIL_SETTINGS_PY = "packages/mail/settings.py"
# Tên biến → tên trường của `MailSettings` có mặc định trong lớp. Ba trường này có
# KIỂU (int/bool/float) nên compose không được truyền chuỗi rỗng; mặc định phải
# trùng lớp cấu hình, nếu không dev/ci chạy bằng một giá trị khác test đơn vị.
_MAIL_TYPED_DEFAULTS = {
    "SMTP_PORT": "smtp_port",
    "SMTP_TIMEOUT_S": "smtp_timeout_s",
}


def _compose_default(var: str) -> str:
    """Giá trị mặc định trong `${VAR:-…}` của `base.yml`; `fail` nếu không có."""
    raw = require_path("deploy/compose/base.yml").read_text(encoding="utf-8")
    m = re.search(rf"\$\{{{var}:-([^}}]*)\}}", raw)
    assert m, f"base.yml: {var} không khai dạng ${{{var}:-…}}"
    return m.group(1)


def test_env_example_mail_vars_point_at_mailpit_for_dev_and_ci() -> None:
    """NO-141: `SMTP_URL` (không mã nào đọc) được thay bằng tám biến của
    `packages/mail/settings.py`. `env.example` là mẫu dev/ci nên trỏ Mailpit trong
    mạng compose, không TLS, không xác thực — `MailSettings` cấm đặt lệch một bên
    của cặp `SMTP_USERNAME`/`SMTP_PASSWORD`."""
    raw = require_path("deploy/compose/env.example").read_text(encoding="utf-8")
    assert "SMTP_URL" not in raw, "env.example: SMTP_URL đã bị thay bằng tám biến của B1-03"
    values = _load_env_lines()
    assert values["MAIL_BACKEND"] == "smtp"
    assert values["SMTP_HOST"] == "mailpit"
    assert values["SMTP_PORT"] == "1025"
    assert values["SMTP_STARTTLS"] == "false"
    assert values["SMTP_USERNAME"] == "", "dev/ci: Mailpit không xác thực"
    assert values["SMTP_PASSWORD"] == "", "dev/ci: Mailpit không xác thực"
    assert "@" in values["MAIL_FROM"], "MAIL_FROM phải là một địa chỉ thư"


def test_compose_mail_typed_defaults_match_mail_settings() -> None:
    """Mặc định `${SMTP_PORT:-…}`/`${SMTP_TIMEOUT_S:-…}` của `base.yml` phải bằng
    mặc định của `MailSettings` — bài học NO-120: một hằng số có hai bản thì bản
    nào đó sẽ lặng lẽ trôi. Trích thẳng từ `packages/mail/settings.py`, không chép
    tay số nào ở phía test."""
    source = require_path(_MAIL_SETTINGS_PY).read_text(encoding="utf-8")
    for var, field in _MAIL_TYPED_DEFAULTS.items():
        # `.*` tham: khai báo có thể chứa dấu `=` bên trong (smtp_port dùng
        # Annotated[int, Field(ge=1, le=65535)]), nên phải lấy dấu `=` CUỐI cùng.
        m = re.search(rf"^    {field}:.*= *([0-9.]+)$", source, re.MULTILINE)
        assert m, f"{_MAIL_SETTINGS_PY}: không đọc được mặc định của {field}"
        expected = m.group(1)
        actual = _compose_default(var)
        assert float(actual) == float(expected), (
            f"base.yml ${{{var}:-{actual}}} lệch mặc định {field}={expected} của MailSettings"
        )


def test_compose_mail_required_vars_have_no_silent_default() -> None:
    """`SMTP_HOST` và `MAIL_FROM` là bắt buộc khi `MAIL_BACKEND=smtp` (validator của
    `MailSettings`). Compose phải dùng `${…:?…}` để thiếu là hỏng NGAY lúc `up`, thay
    vì truyền chuỗi rỗng rồi container chết ở lượt gửi thư đầu tiên (NO-141)."""
    raw = require_path("deploy/compose/base.yml").read_text(encoding="utf-8")
    for var in ("SMTP_HOST", "MAIL_FROM"):
        assert re.search(rf"\$\{{{var}:\?", raw), f"base.yml: {var} phải khai dạng ${{{var}:?…}}"


_ML_ENV_EXAMPLE = "deploy/compose/ml.env.example"
_ML_ENV_PREFIXES = ("ML_", "METRICS_")
_ML_ENV_FORBIDDEN = ("SECRET_KEY", "SECRET_KEY_PREVIOUS", "DATABASE_URL", "REDIS_CACHE_URL", "PUBLIC_BASE_URL")
_ML_ENV_FORBIDDEN_PREFIXES = ("SMTP_", "MAIL_", "POSTGRES_", "MINIO_ROOT_")


def test_ml_env_example_holds_only_ml_knobs() -> None:
    """Mẫu `/etc/appback/ml.env` (NO-085): không khoá ký JWT, DSN Postgres, SMTP, DSN
    cache hay `PUBLIC_BASE_URL`; chỉ `ML_*`/`METRICS_*`; không biến nào trùng
    `environment:` của `ml`/`ml-gpu` ở prod — `environment:` đè `env_file`, đặt trùng là
    vô tác dụng (chú thích đầu `prod.yml`)."""
    values = _load_env_lines(_ML_ENV_EXAMPLE)
    leaked = [n for n in values if n in _ML_ENV_FORBIDDEN or n.startswith(_ML_ENV_FORBIDDEN_PREFIXES)]
    assert not leaked, f"{_ML_ENV_EXAMPLE}: không được chứa {leaked}"
    foreign = [n for n in values if not n.startswith(_ML_ENV_PREFIXES)]
    assert not foreign, f"{_ML_ENV_EXAMPLE}: chỉ nhận {_ML_ENV_PREFIXES}, có {foreign}"
    services = resolve_all_services(require_path("deploy/compose/prod.yml"))
    for name in ("ml", "ml-gpu"):
        shadowed = sorted(set(values) & set(services[name].get("environment") or {}))
        assert not shadowed, f"{_ML_ENV_EXAMPLE}: {shadowed} bị environment: của prod/{name} đè"


def test_env_example_declares_backup_encryption_vars() -> None:
    """C1: `backup.sh` đọc `BACKUP_AGE_RECIPIENT` và `BACKUP_ALLOW_PLAINTEXT`; cả hai phải khai ở `env.example`,
    và cờ opt-out để trống (không bật sẵn bản rõ)."""
    values = _load_env_lines()
    assert "BACKUP_AGE_RECIPIENT" in values
    assert values.get("BACKUP_ALLOW_PLAINTEXT") == ""
