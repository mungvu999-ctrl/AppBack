"""`python -m apps.api.admin_ml_registry.cli reevaluate <mdl_…>` (B6-01 [6] "CLI") và `verify-active` (K-40).

Đưa bản `failed` về `pending` để lịch `requeue_evaluations` gửi đánh giá lại: `attempts 0`,
`requested_at` và mã lỗi NULL, nên lượt lịch kế tiếp coi nó là "chưa từng gửi". Bản không có
hay không ở `failed` (đang chạy, đã `completed`) → thoát 1, không ghi gì.

`verify-active` (K-40): mỗi họ đang kích hoạt một bản dạng `weights_key` thì object ấy phải còn trong kho và đúng
SHA-256 của dòng registry. Thiếu object hay lệch sha → một dòng ra stdout cho mỗi họ lỗi, thoát 1. Vì sao cần:
kích hoạt (N24) chỉ kiểm `evaluation_status`, còn `ml` chỉ biết object mất khi một lượt chạy tới bước ấy
(`MODEL_NOT_FOUND`, lượt `failed`, không tụt về đường cổ điển). Họ cổ điển hay ghim trong ảnh (`pinned_name`)
không có gì trong kho nên bỏ qua. Chỉ đọc.

Mọi việc nằm trong `main()`; nhập module này không chạm DB hay kho.
"""

import argparse
import asyncio
import sys
from typing import Final

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.admin_ml_registry.registry import active_versions
from packages.core.clock import Clock, SystemClock
from packages.db.engine import create_engine, create_sessionmaker, session_scope
from packages.db.models.admin_ml_registry import ModelVersionRow
from packages.db.settings import get_database_settings
from packages.storage.port import ObjectStorage

EXIT_OK: Final = 0
EXIT_FAIL: Final = 1


def build_parser() -> argparse.ArgumentParser:
    """Một lệnh con `reevaluate <version_id>`; argparse tự thoát 2 khi thiếu lệnh hay đối số."""
    parser = argparse.ArgumentParser(prog="python -m apps.api.admin_ml_registry.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    reevaluate = commands.add_parser("reevaluate", help="đưa bản đánh giá lỗi về pending")
    reevaluate.add_argument("version_id", help="id bản, dạng mdl_…")
    commands.add_parser("verify-active", help="bản đang kích hoạt phải có object đủ và đúng sha trong kho")
    return parser


async def _reevaluate(version_id: str) -> bool:
    """`UPDATE … WHERE status = 'failed'` một câu: `True` khi có đúng một dòng được đặt lại.

    Điều kiện `failed` nằm trong chính câu `UPDATE` (không đọc rồi ghi) nên một lượt
    `set_evaluation` chạy song song không bị ghi đè nhầm. Luôn đóng engine.
    """
    engine = create_engine(get_database_settings())
    stmt = (
        update(ModelVersionRow)
        .where(ModelVersionRow.id == version_id, ModelVersionRow.evaluation_status == "failed")
        .values(
            evaluation_status="pending",
            evaluation_attempts=0,
            evaluation_requested_at=None,
            evaluation_error_code=None,
            updated_at=SystemClock().now(),
        )
        .returning(ModelVersionRow.id)
    )
    try:
        async with session_scope(create_sessionmaker(engine)) as db:
            return (await db.execute(stmt)).scalar_one_or_none() is not None
    finally:
        await engine.dispose()


async def verify_active(sessionmaker: async_sessionmaker[AsyncSession], storage: ObjectStorage) -> list[str]:
    """Các họ có bản active dạng `weights_key` mà object thiếu hay lệch sha; mỗi họ một dòng, rỗng = đạt.

    `stat` của kho trả sha256 do `put` ghi, nên không phải đọc cả trọng số. Dòng registry hỏng (`ModelRef` từ chối) là
    ngoại lệ của `active_versions`: để nổi lên, vì không có cách nào nói "đạt" về một dòng không đọc nổi.
    """
    async with session_scope(sessionmaker) as db:
        refs = await active_versions(db)
    problems: list[str] = []
    for family, ref in refs.items():
        if ref.weights_key is None:
            continue
        key = str(ref.weights_key)
        info = await storage.stat(key)
        if info is None:
            problems.append(f"{family}: bản {ref.version_id} thiếu object {key}")
        elif info.sha256 != ref.checksum_sha256:
            problems.append(f"{family}: bản {ref.version_id} lệch sha (kho {info.sha256}, sổ {ref.checksum_sha256})")
    return problems


def _open_storage(clock: Clock) -> ObjectStorage:
    """Kho thật của tiến trình; nhập trễ như `library.assets.open_storage` (`minio` kéo `argon2`, BE-00 §2.1)."""
    from packages.core.settings import get_core_settings
    from packages.storage.factory import create_storage
    from packages.storage.settings import get_storage_settings

    return create_storage(get_storage_settings(), get_core_settings(), clock)


async def _verify_active_main() -> list[str]:
    """`verify_active` với engine và kho của tiến trình; luôn đóng engine."""
    engine = create_engine(get_database_settings())
    try:
        return await verify_active(create_sessionmaker(engine), _open_storage(SystemClock()))
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    """Chạy CLI; in kết quả ra stdout, lý do thất bại ra stderr; trả mã thoát."""
    args = build_parser().parse_args(argv)
    if args.command == "verify-active":
        problems = asyncio.run(_verify_active_main())
        for line in problems:
            sys.stdout.write(f"{line}\n")
        return EXIT_FAIL if problems else EXIT_OK
    if not asyncio.run(_reevaluate(args.version_id)):
        sys.stderr.write(f"{args.version_id}: không có bản này hoặc bản không ở trạng thái failed\n")
        return EXIT_FAIL
    sys.stdout.write(f"{args.version_id}: pending\n")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
