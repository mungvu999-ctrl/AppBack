"""`deploy/redis/broker.sh` và quyền ACL của người dùng `ml` trên redis-broker (NHA-47).

Hai phần: (1) script chạy thật bằng `sh` với `docker-entrypoint.sh`/`chown` giả — từ chối biến thiếu, sai, trùng
hay mật khẩu mẫu ở staging/production; (2) tệp ACL chính script sinh ra được nạp vào Redis thật (container
ephemeral, không chạm Redis dùng chung): `ml` chạy được Celery (worker + `inspect ping` của healthcheck) và các khoá an
toàn của mình, nhưng không xoá được khoá đăng nhập, không ghi Streams thông báo, không FLUSHDB/KEYS/CONFIG SET.
"""

from __future__ import annotations

import os
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
import redis
from celery.contrib.testing.worker import start_worker
from celery.signals import setup_logging

from apps.ml.runtime.gpu import GPU_LOCK_NAME, SafeLockOps
from apps.ml.training_runner.keys import SLOT_KEY, cancel_key, claim_key
from apps.ml.training_runner.redis_sync import delete_if_owner, renew_if_owner
from deploy.tests.support import REPO_ROOT, require_path
from packages.messaging.celery_app import QUEUES, create_celery, install_masked_logging, queue_has_worker
from packages.messaging.redis import (
    SAFE_DB,
    STREAM_DB,
    SyncRedis,
    assert_broker_policy,
    broker_redis_sync,
    sync_result,
    with_db,
)
from packages.messaging.run_cancel import cancel_key as run_cancel_key
from packages.messaging.run_cancel import is_run_cancelled, reset_cancel_client
from packages.messaging.settings import get_messaging_settings, reset_messaging_settings_cache
from packages.messaging.tasks import _deliveries, reset_delivery_client
from packages.observability.settings import reset_observability_settings_cache
from packages.testing.fixtures.messaging import _keep_root_logger, _restoring_process_logging, ephemeral_broker

APP_PASSWORD = "app-pw-for-test"  # noqa: S105 — mật khẩu giả của container Redis tạm
ML_PASSWORD = "ml-pw-for-test"  # noqa: S105 — mật khẩu giả của container Redis tạm
WAIT_S = 10.0
LOGIN_KEY = "auth:login:fail:k:1.2.3.4"
PLACEHOLDER_APP = "change-me-redis-app"
PLACEHOLDER_ML = "change-me-redis-ml"


def _run_broker(tmp_path: Path, **env: str) -> tuple[int, str, Path]:
    """Chạy bản chép của `broker.sh` (đường /tmp, /deploy/redis trỏ vào `tmp_path`, repo); trả (mã, stderr, tệp ACL)."""
    text = require_path("deploy/redis/broker.sh").read_text(encoding="utf-8")
    text = text.replace('"/tmp/', f'"{tmp_path}/').replace('"/deploy/redis/', f'"{REPO_ROOT}/deploy/redis/')
    script = tmp_path / "broker.sh"
    script.write_text(text, encoding="utf-8", newline="\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for name, body in {"chown": "exit 0\n", "docker-entrypoint.sh": f'echo "$@" > "{tmp_path}/args"\n'}.items():
        fake = bin_dir / name
        fake.write_text(f"#!/bin/sh\n{body}", encoding="utf-8", newline="\n")
        fake.chmod(0o755)
    full_env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "APP_ENV": "dev", **env}
    cmd = ["sh", str(script), "--appendonly", "yes"]
    result = subprocess.run(cmd, env=full_env, capture_output=True, text=True, check=False)  # noqa: S603 — lệnh cố định
    return result.returncode, result.stderr, tmp_path / "users.acl"


def test_broker_sh_writes_acl_file_and_execs_redis(tmp_path: Path) -> None:
    """Đường thường: tệp ACL quyền 600 có `default` và `ml`; redis-server nhận nguyên cờ của compose + `--aclfile`."""
    code, err, acl = _run_broker(tmp_path, REDIS_APP_PASSWORD=APP_PASSWORD, REDIS_ML_PASSWORD=ML_PASSWORD)
    assert code == 0, err
    lines = acl.read_text(encoding="utf-8").splitlines()
    assert lines[0] == f"user default on >{APP_PASSWORD} ~* &* +@all"
    assert lines[1].startswith(f"user ml on >{ML_PASSWORD} +@all -@admin -@dangerous ")
    assert acl.stat().st_mode & 0o077 == 0
    assert (tmp_path / "args").read_text(encoding="utf-8").split() == [
        "redis-server", "--appendonly", "yes", "--aclfile", str(acl),
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("env", "needle"),
    [
        ({"REDIS_ML_PASSWORD": ML_PASSWORD}, "REDIS_APP_PASSWORD"),
        ({"REDIS_APP_PASSWORD": APP_PASSWORD, "REDIS_ML_PASSWORD": "has space"}, "REDIS_ML_PASSWORD"),
        ({"REDIS_APP_PASSWORD": "a@b", "REDIS_ML_PASSWORD": ML_PASSWORD}, "REDIS_APP_PASSWORD"),
        ({"REDIS_APP_PASSWORD": ML_PASSWORD, "REDIS_ML_PASSWORD": ML_PASSWORD}, "khác nhau"),
        (
            {"APP_ENV": "production", "REDIS_APP_PASSWORD": "change-me-redis-app", "REDIS_ML_PASSWORD": ML_PASSWORD},
            "change-me",
        ),
        (
            {"APP_ENV": "staging", "REDIS_APP_PASSWORD": APP_PASSWORD, "REDIS_ML_PASSWORD": "change-me-redis-ml"},
            "change-me",
        ),
    ],
)
def test_broker_sh_refuses_bad_passwords(tmp_path: Path, env: dict[str, str], needle: str) -> None:
    """Thiếu, có ký tự phải mã hoá URL, trùng nhau, hay mẫu change-me-* ở staging/production → thoát 1, không chạy."""
    code, err, acl = _run_broker(tmp_path, **env)
    assert code == 1
    assert needle in err
    assert not acl.exists()
    assert not (tmp_path / "args").exists()


def test_broker_sh_accepts_placeholder_passwords_in_dev(tmp_path: Path) -> None:
    """Mật khẩu mẫu của `env.example` chạy được ở dev/ci (stack f14 dựng thẳng từ `env.example`)."""
    code, err, _ = _run_broker(tmp_path, REDIS_APP_PASSWORD=PLACEHOLDER_APP, REDIS_ML_PASSWORD=PLACEHOLDER_ML)
    assert code == 0, err


def _apply_acl(admin: SyncRedis, acl: Path) -> None:
    """Nạp từng dòng `user <tên> <quy tắc…>` của tệp ACL bằng `ACL SETUSER` (`default` sau cùng: kết nối đang mở giữ
    nguyên đăng nhập, kết nối mới mới cần mật khẩu)."""
    users = [line.split() for line in acl.read_text(encoding="utf-8").splitlines()]
    for _, name, *rules in sorted(users, key=lambda parts: parts[1] == "default"):
        admin.execute_command("ACL", "SETUSER", name, *rules)


@pytest.fixture
def ml_broker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[str, str]]:
    """Redis thật mang ACL do `broker.sh` sinh; cấu hình messaging trỏ vào người dùng `ml`. Trả (URL default, URL ml).

    `METRICS_PORT=0` như `messaging_env`: pool `solo` bắn `worker_process_init` ngay trong tiến trình pytest (NO-159).
    """
    code, err, acl = _run_broker(tmp_path, REDIS_APP_PASSWORD=APP_PASSWORD, REDIS_ML_PASSWORD=ML_PASSWORD)
    assert code == 0, err
    with ephemeral_broker(monkeypatch) as admin:
        _apply_acl(admin, acl)
        parts = admin.connection_pool.connection_kwargs
        address = f"{parts['host']}:{parts['port']}/0"
        monkeypatch.setenv("REDIS_BROKER_URL", f"redis://ml:{ML_PASSWORD}@{address}")
        monkeypatch.setenv("METRICS_PORT", "0")
        reset_messaging_settings_cache()
        reset_observability_settings_cache()
        reset_delivery_client()
        reset_cancel_client()
        try:
            yield f"redis://:{APP_PASSWORD}@{address}", f"redis://ml:{ML_PASSWORD}@{address}"
        finally:
            reset_cancel_client()
            reset_observability_settings_cache()


def _wait_for(predicate: Callable[[], bool], timeout_s: float = WAIT_S) -> bool:
    """Hỏi `predicate()` tới khi đúng hay hết `timeout_s`."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def test_ml_acl_runs_celery_worker_and_healthcheck_ping(ml_broker: tuple[str, str]) -> None:
    """Worker Celery của `ml` (cùng `create_celery("ml")`) nhận task ở `ml.infer`, gửi kết quả sang hàng của worker,
    trả lời `inspect ping` (healthcheck K-39); `assert_broker_policy` của `worker_init` đọc được maxmemory-policy."""
    admin_url, _ = ml_broker
    client = broker_redis_sync()
    try:
        assert_broker_policy(client)
    finally:
        client.close()
    app = create_celery("ml", get_messaging_settings())
    ran = threading.Event()

    @app.task(name="ml.infer.acl_probe")
    def probe() -> None:
        """Task thử: gửi một task sang `pipeline.cpu` như bước suy luận báo kết quả."""
        app.send_task("pipeline.acl_probe", queue="pipeline.cpu")
        ran.set()

    setup_logging.connect(_keep_root_logger)
    setup_logging.disconnect(install_masked_logging)
    try:
        with (
            _restoring_process_logging(),
            start_worker(app, queues=["ml.infer"], pool="solo", concurrency=1, perform_ping_check=False),
        ):
            app.send_task("ml.infer.acl_probe", queue="ml.infer")
            assert ran.wait(WAIT_S), "worker ml không chạy được task"
            with redis.Redis.from_url(admin_url) as admin:
                assert _wait_for(lambda: sync_result(admin.llen("pipeline.cpu"), int) == 1)
            assert app.control.ping(timeout=WAIT_S, limit=1), "worker ml không trả lời ping"
            # Lịch quét bù hỏi đúng câu này để biết còn worker ML không (NO-1188).
            assert any(queue_has_worker("ml.infer", timeout_s=2.0) for _ in range(10))
    finally:
        setup_logging.disconnect(_keep_root_logger)
        setup_logging.connect(install_masked_logging)


def test_ml_acl_allows_its_own_safe_keys(ml_broker: tuple[str, str]) -> None:
    """Khoá an toàn mà mã `ml` chạm: bộ đếm lượt giao, khoá GPU, khoá/claim huấn luyện, đọc hai loại cờ huỷ; mọi
    hàng trong `QUEUES` (kombu đẩy tin chưa ack về hàng gốc của nó, kể cả hàng của worker)."""
    _, ml_url = ml_broker
    assert _deliveries(SimpleNamespace(request=SimpleNamespace(id="t-1", retries=0))) == 1
    ops = SafeLockOps(GPU_LOCK_NAME, 5000)
    try:
        token = ops.try_acquire()
        assert token is not None
        assert ops.renew(token) is True
        ops.release_quietly(token)
    finally:
        ops.close()
    assert is_run_cancelled("run-1") is False
    with redis.Redis.from_url(with_db(ml_url, SAFE_DB), decode_responses=True) as safe:
        for key in (SLOT_KEY, claim_key("job-1")):
            assert safe.set(key, "tok", nx=True, px=5000)
            assert renew_if_owner(safe, key, "tok", 5000)
            assert delete_if_owner(safe, key, "tok")
        assert safe.exists(cancel_key("job-1")) == 0
    with redis.Redis.from_url(ml_url) as broker:
        for queue in QUEUES:
            assert broker.rpush(queue, "x") == 1


def test_ml_acl_denies_login_state_streams_and_admin(ml_broker: tuple[str, str]) -> None:
    """Đóng lỗ của audit #10: `ml` không xoá được khoá chặn đăng nhập (DB 2), không ghi thông báo giả (DB 1), không
    FLUSHDB/FLUSHALL/KEYS/SCAN/CONFIG SET, không ghi cờ huỷ; nối không mật khẩu (thành `default`) bị từ chối."""
    admin_url, ml_url = ml_broker
    with redis.Redis.from_url(with_db(admin_url, SAFE_DB), decode_responses=True) as admin:
        admin.set(LOGIN_KEY, "9")
        with redis.Redis.from_url(with_db(ml_url, SAFE_DB)) as safe:
            denied: tuple[Callable[[], object], ...] = (
                safe.flushdb,
                safe.flushall,
                lambda: safe.keys("*"),
                safe.scan,
                lambda: safe.config_set("maxmemory-policy", "allkeys-lru"),
                lambda: safe.delete(LOGIN_KEY),
                lambda: safe.set("rl:auth_login:k", "0"),
                lambda: safe.set(run_cancel_key("run-1"), "1"),
                lambda: safe.set(cancel_key("job-1"), "1"),
            )
            for call in denied:
                with pytest.raises(redis.exceptions.NoPermissionError):
                    call()
        with (
            redis.Redis.from_url(with_db(ml_url, STREAM_DB)) as streams,
            pytest.raises(redis.exceptions.NoPermissionError),
        ):
            streams.xadd("events:user:u-1", {"type": "fake"})
        assert admin.get(LOGIN_KEY) == "9"
    anonymous_url = admin_url.replace(f":{APP_PASSWORD}@", "")
    with redis.Redis.from_url(anonymous_url) as anonymous, pytest.raises(redis.exceptions.AuthenticationError):
        anonymous.ping()
