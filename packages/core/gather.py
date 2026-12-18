"""`gather_in_order`: chạy song song vài lượt đọc độc lập mà lỗi nổi lên y như khi chạy tuần tự.

`asyncio.gather` thường ném lỗi **xong trước** — thứ tự đó phụ thuộc mạng. Ở đây mọi lượt chạy hết rồi lỗi của
đối số **đứng trước** thắng, đúng lỗi mà bản tuần tự `a = await x; b = await y` sẽ ném. Khác duy nhất: lượt đứng
sau lượt hỏng vẫn chạy (bản tuần tự không chạy tới), nên chỉ dùng cho lượt không có tác dụng phụ (đọc kho).
"""

import asyncio
from collections.abc import Awaitable
from typing import overload


@overload
async def gather_in_order[A, B](a: Awaitable[A], b: Awaitable[B], /) -> tuple[A, B]: ...


@overload
async def gather_in_order[A, B, C](a: Awaitable[A], b: Awaitable[B], c: Awaitable[C], /) -> tuple[A, B, C]: ...


async def gather_in_order(*aws: Awaitable[object]) -> tuple[object, ...]:
    """Kết quả theo thứ tự đối số; có lượt hỏng thì ném lỗi của lượt hỏng đứng trước nhất (sau khi mọi lượt xong)."""
    outcomes = await asyncio.gather(*aws, return_exceptions=True)
    for outcome in outcomes:
        if isinstance(outcome, BaseException):
            raise outcome
    return tuple(outcomes)
