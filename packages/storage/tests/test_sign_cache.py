"""Bộ nhớ URL ký của `S3Storage` (PERF): URL y hệt bản ký thẳng, khác khi đầu vào khác, không vượt giờ, có trần.

Ký là phép tính cục bộ (vùng ghim) nên test không cần MinIO: client trỏ một host không tồn tại.
"""

import random
import threading
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest
from minio import Minio

from packages.storage import keys, s3
from packages.storage.port import SIGNED_URL_TTL, SignRequest, content_disposition, content_type_of, expiry
from packages.storage.s3 import S3Storage, http_client
from packages.storage.sniff import ImageKind, Kind
from packages.testing.fixtures.clock import FakeClock

PROJECT = "prj_01ARZ3NDEKTSV4RRFFQ69G5FAV"
FLOOR = "L-ABCDEFGHIJ"
UPLOAD = "upl_01ARZ3NDEKTSV4RRFFQ69G5FBW"
PUBLIC_HOST = "files.appback.test:9000"
BUCKET = "bucket-ky"
START = datetime(2026, 3, 4, 10, 17, 5, tzinfo=UTC)


def _client(secret: str = "y" * 8, host: str = PUBLIC_HOST) -> Minio:
    """Client ký cục bộ (vùng ghim, khoá tĩnh)."""
    return Minio(
        host, access_key="x" * 8, secret_key=secret, secure=False, region="us-east-1", http_client=http_client()
    )


def _storage(clock: FakeClock, client: Minio | None = None) -> S3Storage:
    """Kho chỉ dùng để ký: client nội bộ không bao giờ bị gọi."""
    public = client or _client()
    return S3Storage(client=public, public_client=public, bucket=BUCKET, clock=clock)


def _old_presign_all(
    bucket: str, client: Minio, requests: Sequence[SignRequest], kinds: Sequence[Kind | None], signed_at: datetime
) -> list[str]:
    """Bản tham chiếu: thân `_presign_all` **trước** khi có bộ nhớ (ec6d40d6), ký thẳng từng khoá."""
    return [
        client.presigned_get_object(
            bucket,
            r.key,
            expires=SIGNED_URL_TTL,
            response_headers={
                "response-content-disposition": content_disposition(r.disposition, r.filename),
                "response-content-type": content_type_of(kind),
            },
            request_date=signed_at,
        )
        for r, kind in zip(requests, kinds, strict=True)
    ]


def _random_request(rng: random.Random) -> SignRequest:
    """Khoá trang ngẫu nhiên; `inline` kèm `kind` (khỏi `stat`), `attachment` có hay không tên tệp Unicode."""
    key = keys.upload_page(PROJECT, FLOOR, UPLOAD, rng.randrange(40))
    if rng.random() < 0.3:
        return SignRequest(key, "inline", kind="png")
    filename = rng.choice([None, "a.png", "bản vẽ.png", 'x"; y=1.png', "ống nước 1:100.pdf", ""])
    kind: ImageKind | None = "png" if rng.random() < 0.5 else None
    return SignRequest(key, "attachment", filename=filename, kind=kind)


def _kinds(requests: Sequence[SignRequest]) -> list[Kind | None]:
    """`kind` mà `resolve_kind` trả cho lô (đều truyền sẵn hay `attachment` không `kind` → `None`)."""
    return [r.kind for r in requests]


def _count_presigns(client: Minio, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Bọc `presigned_get_object` thật để đếm số lần ký thật (vẫn ký thật)."""
    calls: list[str] = []
    real = client.presigned_get_object

    def counting(*args: Any, **kwargs: Any) -> str:
        """Ghi khoá rồi ký bằng hàm thật."""
        calls.append(args[1])
        return real(*args, **kwargs)

    monkeypatch.setattr(client, "presigned_get_object", counting)
    return calls


async def test_signed_urls__cached_urls_equal_direct_signing_randomized() -> None:
    """2.000 yêu cầu ngẫu nhiên rải trên 3 ngày: URL và hạn (lượt đầu và lượt trúng bộ nhớ) đúng bằng bản ký thẳng."""
    rng = random.Random(20261218)  # noqa: S311 — dữ liệu thử tất định theo seed
    clock = FakeClock(START)
    storage = _storage(clock)
    reference = _client()
    for _ in range(40):
        clock.set(START + timedelta(minutes=rng.randrange(3 * 24 * 60)))
        requests = [_random_request(rng) for _ in range(50)]
        signed_at, expires_at = expiry(clock)
        expected = _old_presign_all(BUCKET, reference, requests, _kinds(requests), signed_at)
        for _ in range(2):  # lần hai đi qua bộ nhớ
            signed = await storage.signed_urls(requests)
            assert [s.url for s in signed] == expected
            assert {s.expires_at for s in signed} == {expires_at}


async def test_signed_urls__hits_within_the_hour_and_resigns_across_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """Trong cùng giờ không ký lại; sang giờ mới thì ký lại, URL khác, hạn lùi đúng một giờ, và không vượt giờ."""
    clock = FakeClock(START)
    client = _client()
    storage = _storage(clock, client)
    calls = _count_presigns(client, monkeypatch)
    request = [SignRequest(keys.upload_page(PROJECT, FLOOR, UPLOAD, 0), "attachment", filename="a.png")]

    first = await storage.signed_urls(request)
    clock.set(START.replace(minute=59, second=59, microsecond=999_999))
    again = await storage.signed_urls(request)
    assert again == first
    assert len(calls) == 1

    clock.set(START.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
    later = await storage.signed_urls(request)
    assert len(calls) == 2
    assert later[0].url != first[0].url
    assert later[0].expires_at - first[0].expires_at == timedelta(hours=1)
    assert later[0].expires_at > clock.now()


async def test_signed_urls__any_differing_input_gives_a_different_url() -> None:
    """Khoá, kiểu trả, tên tệp, `kind`, giờ ký, bucket, khoá bí mật, endpoint: đổi một thứ là URL khác."""
    clock = FakeClock(START)
    storage = _storage(clock)
    page0, page1 = keys.upload_page(PROJECT, FLOOR, UPLOAD, 0), keys.upload_page(PROJECT, FLOOR, UPLOAD, 1)
    variants = [
        SignRequest(page0, "attachment"),
        SignRequest(page1, "attachment"),
        SignRequest(page0, "inline", kind="png"),
        SignRequest(page0, "attachment", kind="png"),
        SignRequest(page0, "attachment", filename="a.png"),
        SignRequest(page0, "attachment", filename="b.png"),
    ]
    urls = [s.url for s in await storage.signed_urls(variants)]
    clock.advance(timedelta(hours=1))
    urls.append((await storage.signed_urls(variants[:1]))[0].url)
    clock.set(START)
    for other in (
        S3Storage(client=_client(), public_client=_client(), bucket="bucket-khac", clock=clock),
        _storage(clock, _client(secret="z" * 8)),
        _storage(clock, _client(host="files2.appback.test:9000")),
    ):
        urls.append((await other.signed_urls(variants[:1]))[0].url)
    assert len(set(urls)) == len(urls)


def test_presign_all__instant_in_another_timezone_matches_direct_signing() -> None:
    """Hai `datetime` cùng thời điểm khác múi giờ so bằng nhau: mỗi mốc vẫn ra đúng URL của bản ký thẳng với chính mốc
    đó, và khoá nhớ (`isoformat`) giữ hai mục riêng — không dựa vào việc `minio` có đổi mốc về UTC hay không."""
    clock = FakeClock(START)
    client = _client()
    storage = _storage(clock, client)
    requests = [SignRequest(keys.upload_page(PROJECT, FLOOR, UPLOAD, 3), "attachment")]
    utc_at = START.replace(minute=0, second=0)
    local_at = utc_at.astimezone(timezone(timedelta(hours=7)))
    assert utc_at == local_at
    for at in (utc_at, local_at, utc_at, local_at):
        assert storage._presign_all(client, requests, [None], at) == _old_presign_all(
            BUCKET, client, requests, [None], at
        )
    assert storage._presign_cached.cache_info().currsize == 2


async def test_signed_urls__cache_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    """Trần `SIGN_CACHE_SIZE` giữ số mục; mục bị đẩy ra được ký lại y hệt."""
    monkeypatch.setattr(s3, "SIGN_CACHE_SIZE", 4)
    clock = FakeClock(START)
    storage = _storage(clock)
    requests = [SignRequest(keys.upload_page(PROJECT, FLOOR, UPLOAD, i), "attachment") for i in range(10)]
    expected = _old_presign_all(BUCKET, _client(), requests, _kinds(requests), expiry(clock)[0])

    for _ in range(2):
        assert [s.url for s in await storage.signed_urls(requests)] == expected
        info = storage._presign_cached.cache_info()
        assert info.maxsize == 4
        assert info.currsize == 4


def test_presign_all__concurrent_threads_get_identical_urls() -> None:
    """8 luồng ký chồng lên nhau cùng lúc (như `to_thread` của nhiều request): mọi kết quả đúng bản ký thẳng."""
    rng = random.Random(5)  # noqa: S311 — dữ liệu thử tất định theo seed
    clock = FakeClock(START)
    client = _client()
    storage = _storage(clock, client)
    signed_at = expiry(clock)[0]
    batches = [[_random_request(rng) for _ in range(200)] for _ in range(8)]
    barrier = threading.Barrier(len(batches))

    def sign(batch: list[SignRequest]) -> list[str]:
        """Chờ đủ luồng rồi ký cùng lúc."""
        barrier.wait()
        return storage._presign_all(client, batch, _kinds(batch), signed_at)

    with ThreadPoolExecutor(len(batches)) as pool:
        results = list(pool.map(sign, batches))
    for batch, urls in zip(batches, results, strict=True):
        assert urls == _old_presign_all(BUCKET, client, batch, _kinds(batch), signed_at)
