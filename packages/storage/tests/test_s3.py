"""Riêng `S3Storage`: MinIO thật (K23), URL ký phục vụ được, phụ thuộc hỏng (C13)."""

import asyncio
import errno
import hashlib
import logging
import secrets
import tempfile
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import httpx
import pytest
from minio import Minio
from minio.error import S3Error

from packages.core.error_codes import DEPENDENCY_UNAVAILABLE, INTERNAL
from packages.core.errors import AppError
from packages.storage import keys
from packages.storage.port import SignRequest
from packages.storage.s3 import S3Storage, http_client
from packages.storage.tests.fault_proxy import Fault, FaultProxy, delete_error_xml, fault_proxy, s3_error_xml
from packages.testing.fixtures.clock import FakeClock
from packages.testing.fixtures.services import ephemeral_minio, refused_url
from packages.testing.fixtures.storage import drop_own_bucket

PROJECT = "prj_01ARZ3NDEKTSV4RRFFQ69G5FAV"
FLOOR = "L-ABCDEFGHIJ"
UPLOAD = "upl_01ARZ3NDEKTSV4RRFFQ69G5FBW"
KEY = keys.upload_page(PROJECT, FLOOR, UPLOAD, 0)
PNG = b"\x89PNG\r\n\x1a\n" + b"pixels" * 8
MAX_BYTES = 64 * 1024 * 1024
PUBLIC_HOST = "files.appback.test:9000"
DELETE_BATCH = 1000
"""Trần khoá mỗi lượt `DeleteObjects` của S3 (`minio.remove_objects` gom theo trần này)."""
WRITE_CONCURRENCY = 8
"""Trần lượt ghi song song: dưới `maxsize=10` của pool `http_client`, không nghẽn MinIO dùng chung."""


def client_for(endpoint: str, access_key: str = "x" * 8, secret_key: str = "y" * 8) -> Minio:
    """Client `minio` trỏ `endpoint` (dạng `host:port`), vùng ghim nên ký không ra mạng."""
    return Minio(
        endpoint,
        access_key=access_key,
        secret_key=secret_key,
        secure=False,
        region="us-east-1",
        http_client=http_client(),
    )


def storage_on(client: Minio, bucket: str, clock: FakeClock, public: Minio | None = None) -> S3Storage:
    """Kho trên `bucket` cho trước; `public` khác `client` để kiểm host của URL ký."""
    return S3Storage(client=client, public_client=public or client, bucket=bucket, clock=clock)


async def test_signed_url_serves_the_object(s3_storage: S3Storage, fake_clock: FakeClock) -> None:
    """URL ký tải được thật, kèm `Content-Disposition: attachment` (BE-00 §8)."""
    fake_clock.set(datetime.now(UTC))  # MinIO từ chối URL ký bằng mốc 2026-01-01
    await s3_storage.put(KEY, PNG, content_type="image/png", max_bytes=MAX_BYTES)

    signed = await s3_storage.signed_url(KEY, disposition="attachment", filename="bản vẽ.png")
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.get(signed.url)

    assert response.status_code == 200
    assert response.content == PNG
    assert response.headers["content-disposition"].startswith("attachment")
    assert "ban ve.png" in response.headers["content-disposition"]


async def test_signed_url_uses_the_public_endpoint_without_network(
    minio_endpoint: tuple[str, str, str], fake_clock: FakeClock
) -> None:
    """Ký là phép tính cục bộ: host lấy từ `S3_PUBLIC_ENDPOINT`, không gọi MinIO."""
    endpoint, access_key, secret_key = minio_endpoint
    storage = storage_on(
        client_for(endpoint, access_key, secret_key),
        "bucket-nao-do",
        fake_clock,
        public=client_for(PUBLIC_HOST, access_key, secret_key),
    )

    signed = await storage.signed_url(KEY, disposition="attachment")

    assert urlsplit(signed.url).netloc == PUBLIC_HOST
    assert "X-Amz-Signature" in signed.url


async def test_multipart_upload_keeps_the_checksum(s3_storage: S3Storage) -> None:
    """Object 17 MiB đi đường multipart; `sha256` trong metadata vẫn đúng (M02)."""
    payload = PNG + b"\x00" * (17 * 1024 * 1024)
    written = await s3_storage.put(KEY, payload, content_type="image/png", max_bytes=MAX_BYTES)

    stored = await s3_storage.stat(KEY)

    assert stored is not None
    assert stored.size == len(payload)
    assert stored.sha256 == hashlib.sha256(payload).hexdigest() == written.sha256
    assert stored.kind == "png"


async def test_put_on_stopped_minio_returns_503(fake_clock: FakeClock) -> None:
    """C13: container thật bị dừng → 503 `DEPENDENCY_UNAVAILABLE` + `Retry-After`."""
    container = ephemeral_minio()
    config = container.get_config()
    client = client_for(config["endpoint"], config["access_key"], config["secret_key"])
    bucket = "bucket-ephemeral"
    client.make_bucket(bucket)
    storage = storage_on(client, bucket, fake_clock)
    await storage.put(KEY, PNG, content_type="image/png", max_bytes=MAX_BYTES)

    container.stop()

    with pytest.raises(AppError, match="DEPENDENCY_UNAVAILABLE") as raised:
        await storage.put(KEY, PNG, content_type="image/png", max_bytes=MAX_BYTES)
    assert raised.value.code.status == 503
    assert raised.value.retry_after == 5


async def test_refused_endpoint_returns_503(fake_clock: FakeClock) -> None:
    """Endpoint từ chối kết nối → 503 `DEPENDENCY_UNAVAILABLE` (C13)."""
    storage = storage_on(client_for(urlsplit(refused_url("http")).netloc), "bucket-nao-do", fake_clock)

    with pytest.raises(AppError, match="DEPENDENCY_UNAVAILABLE"):
        await storage.stat(KEY)


async def test_stat_does_not_turn_a_denied_request_into_a_missing_object(
    minio_endpoint: tuple[str, str, str], fake_clock: FakeClock
) -> None:
    """Sai khoá → `AccessDenied` phải nổi lên; chỉ `NoSuchKey` mới là `None`."""
    endpoint, access_key, _ = minio_endpoint
    storage = storage_on(client_for(endpoint, access_key, "sai-khoa-bi-mat"), "bucket-nao-do", fake_clock)

    with pytest.raises(S3Error, match="AccessDenied"):
        await storage.stat(KEY)


async def test_open_read_on_a_missing_bucket_raises(
    minio_endpoint: tuple[str, str, str], fake_clock: FakeClock
) -> None:
    """`NoSuchBucket` là sự cố cấu hình, không phải 404 của người dùng."""
    endpoint, access_key, secret_key = minio_endpoint
    storage = storage_on(client_for(endpoint, access_key, secret_key), "bucket-chua-tao-bao-gio", fake_clock)

    with pytest.raises(S3Error, match="NoSuchBucket"):
        [chunk async for chunk in storage.open_read(KEY)]


async def test_ensure_bucket_is_idempotent_and_survives_minio_cors(
    minio_endpoint: tuple[str, str, str],
    fake_clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
    request: pytest.FixtureRequest,
) -> None:
    """MinIO trả `NotImplemented` cho `PutBucketCors` → ghi log, không ném lỗi."""
    endpoint, access_key, secret_key = minio_endpoint
    client = client_for(endpoint, access_key, secret_key)
    bucket = f"bucket-ensure-{secrets.token_hex(6)}"
    storage = storage_on(client, bucket, fake_clock)
    request.addfinalizer(lambda: drop_own_bucket(client, bucket))

    with caplog.at_level(logging.INFO, logger="packages.storage.s3"):
        await storage.ensure_bucket("https://appback.test")
        await storage.ensure_bucket("https://appback.test")

    assert [record.message for record in caplog.records] == ["cors_managed_by_server"] * 2
    await storage.put(KEY, PNG, content_type="image/png", max_bytes=MAX_BYTES)
    assert await storage.stat(KEY) is not None


@pytest.fixture
def proxied(minio_endpoint: tuple[str, str, str], fake_clock: FakeClock) -> Iterator[tuple[S3Storage, FaultProxy]]:
    """Kho trỏ qua proxy tiêm lỗi (`fault_proxy.py`), bucket riêng trên MinIO thật."""
    endpoint, access_key, secret_key = minio_endpoint
    bucket = f"test-{secrets.token_hex(6)}"
    direct = client_for(endpoint, access_key, secret_key)
    direct.make_bucket(bucket)
    with fault_proxy(endpoint) as proxy:
        yield storage_on(client_for(proxy.endpoint, access_key, secret_key), bucket, fake_clock), proxy
    drop_own_bucket(direct, bucket)


@pytest.mark.parametrize(("status", "code"), [(500, "InternalError"), (503, "SlowDown")])
async def test_server_error_with_xml_body_returns_503(
    proxied: tuple[S3Storage, FaultProxy], status: int, code: str
) -> None:
    """NO-009: 5xx **có thân XML** (S3 quá tải) → 503 + `Retry-After`, không lọt `S3Error` thô (C13)."""
    storage, proxy = proxied
    await storage.put(KEY, PNG, content_type="image/png", max_bytes=MAX_BYTES)
    proxy.faults.append(Fault("GET", status, s3_error_xml(code)))

    with pytest.raises(AppError, match="DEPENDENCY_UNAVAILABLE") as raised:
        [chunk async for chunk in storage.open_read(KEY)]

    assert raised.value.retry_after == 5
    assert b"".join([chunk async for chunk in storage.open_read(KEY)]) == PNG


async def test_delete_prefix_deletes_in_batches(proxied: tuple[S3Storage, FaultProxy]) -> None:
    """NO-010, NO-072: 1001 object → đúng 2 lượt `DeleteObjects` (≤ 1000 khoá/lượt), không một `DELETE` nào."""
    storage, proxy = proxied
    gate = asyncio.Semaphore(WRITE_CONCURRENCY)

    async def put_page(index: int) -> None:
        """Ghi một ảnh trang, giữ trần đồng thời."""
        async with gate:
            page = keys.upload_page(PROJECT, FLOOR, UPLOAD, index)
            await storage.put(page, PNG, content_type="image/png", max_bytes=MAX_BYTES)

    async with asyncio.TaskGroup() as group:
        for index in range(DELETE_BATCH + 1):
            group.create_task(put_page(index))
    proxy.requests.clear()

    await storage.delete_prefix(keys.project_prefix(PROJECT))

    assert [method for method, _ in proxy.requests].count("DELETE") == 0
    assert len([path for method, path in proxy.requests if method == "POST" and "delete" in path]) == 2
    assert len([method for method, path in proxy.requests if method == "POST"]) == 2
    assert [info async for info in storage.list_prefix(keys.project_prefix(PROJECT))] == []


async def test_delete_prefix_reports_objects_it_could_not_delete(
    proxied: tuple[S3Storage, FaultProxy], caplog: pytest.LogCaptureFixture
) -> None:
    """Lỗi từng object trong `DeleteResult` (200) không bị nuốt: dọn rác phải biết mình dọn sót."""
    storage, proxy = proxied
    await storage.put(KEY, PNG, content_type="image/png", max_bytes=MAX_BYTES)
    proxy.faults.append(Fault("POST", 200, delete_error_xml(KEY, "AccessDenied"), query="delete"))

    with caplog.at_level(logging.WARNING, logger="packages.storage.s3"), pytest.raises(AppError) as caught:
        await storage.delete_prefix(keys.project_prefix(PROJECT))

    assert caught.value.code is DEPENDENCY_UNAVAILABLE
    (record,) = [r for r in caplog.records if r.message == "s3_delete_prefix_partial"]
    assert (record.failed, record.shown) == (1, f"{KEY}: AccessDenied")  # type: ignore[attr-defined]


class _FullDiskSpool:
    """Bộ đệm mà mọi lần ghi đều gặp đĩa đầy — tiêm lỗi cho nhánh đệm xuống đĩa của `put`."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        """Nhận mọi tham số của `SpooledTemporaryFile` và bỏ qua."""

    def __enter__(self) -> "_FullDiskSpool":
        """Vào ngữ cảnh `with`: trả chính bộ đệm giả."""
        return self

    def __exit__(self, *args: object) -> None:
        """Không giữ tài nguyên nào."""

    def write(self, data: bytes) -> int:
        """Luôn báo đĩa đầy."""
        raise OSError(errno.ENOSPC, "tiêm lỗi đĩa đầy")

    def seek(self, offset: int) -> int:
        """Trả nguyên `offset` (bộ đệm giả không có dữ liệu)."""
        return offset


async def test_put_on_a_full_spool_disk_returns_503(s3_storage: S3Storage, monkeypatch: pytest.MonkeyPatch) -> None:
    """NO-014: đĩa đầy khi đệm luồng vào → 503 như bản local (C13), không `OSError` thô ra 500."""
    monkeypatch.setattr(tempfile, "SpooledTemporaryFile", _FullDiskSpool)

    with pytest.raises(AppError, match="DEPENDENCY_UNAVAILABLE") as raised:
        await s3_storage.put(KEY, PNG, content_type="image/png", max_bytes=MAX_BYTES)

    assert raised.value.retry_after == 5
    monkeypatch.undo()
    assert await s3_storage.stat(KEY) is None


async def test_ensure_bucket_raises_when_cors_is_refused(proxied: tuple[S3Storage, FaultProxy]) -> None:
    """NO-015: chỉ `NotImplemented` (CORS do MinIO tự đặt) được bỏ qua; S3 từ chối CORS phải nổi lên."""
    storage, proxy = proxied
    proxy.faults.append(Fault("PUT", 403, s3_error_xml("AccessDenied"), query="cors"))

    with pytest.raises(S3Error, match="AccessDenied"):
        await storage.ensure_bucket("https://appback.test")


async def test_delete__missing_bucket_is_an_app_error(
    minio_endpoint: tuple[str, str, str], fake_clock: FakeClock
) -> None:
    """NO-230: `NoSuchBucket` (4xx) của `delete` thành `AppError` `INTERNAL`, không `Retry-After`."""
    endpoint, access_key, secret_key = minio_endpoint
    storage = storage_on(client_for(endpoint, access_key, secret_key), "bucket-chua-tao-bao-gio", fake_clock)

    with pytest.raises(AppError) as exc:
        await storage.delete(KEY)
    assert exc.value.code is INTERNAL
    assert exc.value.retry_after is None


async def test_delete__denied_request_is_an_app_error(
    minio_endpoint: tuple[str, str, str], fake_clock: FakeClock
) -> None:
    """NO-230: khoá bí mật sai (MinIO trả `SignatureDoesNotMatch`) thành `AppError` `INTERNAL`, không `Retry-After`."""
    endpoint, access_key, _ = minio_endpoint
    storage = storage_on(client_for(endpoint, access_key, "sai-khoa-bi-mat"), "bucket-nao-do", fake_clock)

    with pytest.raises(AppError) as exc:
        await storage.delete(KEY)
    assert exc.value.code is INTERNAL
    assert exc.value.retry_after is None


async def test_signed_url__without_a_public_client_is_refused(
    minio_endpoint: tuple[str, str, str], fake_clock: FakeClock
) -> None:
    """Tiến trình không có `PUBLIC_BASE_URL` (ml): kho S3 dựng với `public_client=None` từ chối ký (NO-203)."""
    endpoint, access_key, secret_key = minio_endpoint
    client = client_for(endpoint, access_key, secret_key)
    storage = S3Storage(client=client, public_client=None, bucket="b", clock=fake_clock)

    with pytest.raises(RuntimeError, match="PUBLIC_BASE_URL"):
        await storage.signed_url(KEY, disposition="attachment")


def _record_presign_threads(storage: S3Storage, monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Bọc `presigned_get_object` thật của client công khai để ghi mã luồng mỗi lần ký (vẫn ký thật)."""
    threads: list[int] = []
    client = storage._public_client
    assert client is not None
    real = client.presigned_get_object

    def recording(*args: Any, **kwargs: Any) -> str:
        """Ghi luồng gọi rồi ký bằng hàm thật."""
        threads.append(threading.get_ident())
        return real(*args, **kwargs)

    monkeypatch.setattr(client, "presigned_get_object", recording)
    return threads


async def test_signed_url__presigns_off_the_event_loop(s3_storage: S3Storage, monkeypatch: pytest.MonkeyPatch) -> None:
    """NO-207: ký là việc CPU nên không chạy trên luồng của vòng sự kiện."""
    threads = _record_presign_threads(s3_storage, monkeypatch)

    await s3_storage.signed_url(KEY, disposition="attachment")

    assert threads
    assert threading.get_ident() not in threads


async def test_signed_urls__signs_a_whole_batch_in_one_thread(
    s3_storage: S3Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """NO-207: 1.000 khoá là một lượt chuyển luồng, không phải 1.000."""
    threads = _record_presign_threads(s3_storage, monkeypatch)
    requests = [SignRequest(KEY, "attachment", filename=f"{i}.png") for i in range(1000)]

    signed = await s3_storage.signed_urls(requests)

    assert len(signed) == 1000
    assert len(set(threads)) == 1
    assert len(threads) == 1000
    assert threading.get_ident() not in threads
