"""`gather_in_order`: kết quả và lỗi giống hệt bản `await` tuần tự, dù lượt nào xong trước."""

import asyncio
import itertools
import random
from collections.abc import Coroutine
from typing import Any

import pytest

from packages.core.gather import gather_in_order


class _BoomError(Exception):
    """Lỗi đánh dấu theo vị trí, để biết lượt nào thắng."""


async def _step(position: int, outcome: str, delay: float, ran: list[int]) -> int:
    """Một lượt đọc giả: chờ `delay` rồi trả `position` hay ném lỗi mang `position`."""
    await asyncio.sleep(delay)
    ran.append(position)
    if outcome == "fail":
        raise _BoomError(position)
    return position


async def _sequential(outcomes: tuple[str, ...]) -> tuple[int, ...]:
    """Bản tham chiếu: `await` lần lượt như mã cũ."""
    ran: list[int] = []
    return tuple([await _step(i, outcome, 0, ran) for i, outcome in enumerate(outcomes)])


async def _parallel(outcomes: tuple[str, ...], delays: tuple[float, ...], ran: list[int]) -> tuple[object, ...]:
    """Bản mới với độ trễ cho trước (lượt sau có thể xong trước)."""
    steps = [_step(i, outcome, delay, ran) for i, (outcome, delay) in enumerate(zip(outcomes, delays, strict=True))]
    if len(steps) == 2:
        return await gather_in_order(steps[0], steps[1])
    return await gather_in_order(steps[0], steps[1], steps[2])


async def _outcome(call: Coroutine[Any, Any, tuple[object, ...]]) -> tuple[str, object]:
    """`("ok", kết quả)` hay `("err", vị trí lỗi)` của một lời gọi."""
    try:
        return "ok", await call
    except _BoomError as exc:
        return "err", exc.args[0]


@pytest.mark.parametrize("size", [2, 3])
async def test_gather_in_order__matches_sequential_for_every_outcome_and_timing(size: int) -> None:
    """Mọi tổ hợp thành/hỏng x mọi thứ tự xong (độ trễ hoán vị): cùng kết quả, cùng lỗi thắng với bản tuần tự."""
    for outcomes in itertools.product(("ok", "fail"), repeat=size):
        for order in itertools.permutations(range(size)):
            delays = tuple(0.001 * order[i] for i in range(size))
            ran: list[int] = []
            expected = await _outcome(_sequential(outcomes))
            got = await _outcome(_parallel(outcomes, delays, ran))
            assert got == expected, (outcomes, delays)
            assert sorted(ran) == list(range(size))  # mọi lượt đã chạy xong trước khi lỗi nổi lên


async def test_gather_in_order__later_failure_finishing_first_does_not_win() -> None:
    """Lượt 2 hỏng xong trước, lượt 1 hỏng xong sau: lỗi của lượt 1 thắng (asyncio.gather thường ném lỗi lượt 2)."""
    ran: list[int] = []
    with pytest.raises(_BoomError) as excinfo:
        await _parallel(("fail", "fail"), (0.02, 0.0), ran)
    assert excinfo.value.args == (0,)


async def test_gather_in_order__runs_concurrently() -> None:
    """Ba lượt cùng chờ: tổng thời gian ~ một lượt, không phải ba."""
    loop = asyncio.get_running_loop()
    started = loop.time()
    assert await _parallel(("ok", "ok", "ok"), (0.3, 0.3, 0.3), []) == (0, 1, 2)
    assert loop.time() - started < 0.6  # tuần tự là 0,9 s


async def test_gather_in_order__randomized() -> None:
    """Ngẫu nhiên có hạt giống: 200 lượt so với bản tuần tự."""
    rng = random.Random(7)  # noqa: S311 — dữ liệu thử tất định theo seed
    for _ in range(200):
        size = rng.choice((2, 3))
        outcomes = tuple(rng.choice(("ok", "fail")) for _ in range(size))
        delays = tuple(rng.choice((0.0, 0.0005, 0.001)) for _ in range(size))
        assert await _outcome(_parallel(outcomes, delays, [])) == await _outcome(_sequential(outcomes))
