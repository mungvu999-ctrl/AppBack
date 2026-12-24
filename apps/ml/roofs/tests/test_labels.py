"""Nhãn mái đọc cạnh mũi tên và dấu cốt (MAI-01): ô chữ đúng chỗ, dạng chuẩn, và nối vào chữ của bộ dò.

Bộ nhận dạng ở đây là hàm trả chữ định sẵn theo cỡ ô; độ đúng của mô hình thật trên tờ mái đo ở `changes/MAI-01.md`.
"""

import numpy as np
from numpy.typing import NDArray

from apps.ml.roofs import roof_labels, with_roof_labels
from packages.ml_contracts.artifacts import BoxPx, TextPx
from packages.vision.roofs.tests.roof_drawing import RoofDrawing


def _page() -> RoofDrawing:
    """Một mũi tên xuống, một mũi tên sang phải, một dấu cốt."""
    page = RoofDrawing()
    page.arrow((3000, 3000), (0, 1))
    page.arrow((9000, 3000), (1, 0))
    page.level("", (6000, 6000))
    return page


def _text(text: str, box: tuple[float, float, float, float]) -> TextPx:
    """Một dòng chữ của bộ dò."""
    return TextPx(text=text, box=BoxPx(x_min=box[0], y_min=box[1], x_max=box[2], y_max=box[3]), confidence=0.9)


def test_labels_sit_beside_arrows_and_level_marks() -> None:
    """Hai nhãn dốc (cả cuống dọc lẫn ngang) và một cốt kèm chữ dòng dưới; hộp nằm cạnh ký hiệu của nó."""
    page, seen = _page(), []

    def read(patch: NDArray[np.uint8]) -> tuple[str, float]:
        """Ô nhãn dốc cao 26 px, ô cốt cũng 26 nhưng rộng khác; ảnh đã phóng đôi và xoay về nằm ngang."""
        seen.append(patch.shape[:2])
        height, width = patch.shape[:2]
        assert width > height
        return {168: ("i=30C", 0.9), 140: ("+6,900", 0.9)}.get(width, ("mép mai", 0.8))

    first, second, level = roof_labels(page.image, read)
    assert [first.text, second.text] == ["i = 30°", "i = 30°"]
    assert level.text == "+6.900 mép mai"
    x, y = page.px((6000, 6000))
    assert level.box.x_min > x
    assert level.box.y_min < y < level.box.y_max + 14
    assert len(seen) == 4


def test_unreadable_or_unsure_patches_give_no_label() -> None:
    """Chữ sai dạng, độ tin thấp, hay ô thò ra ngoài trang → không nhãn; `%` giữ nguyên là dốc thoát nước; chữ dòng dưới
    không nói về mái thì không kèm."""
    page = _page()
    assert roof_labels(page.image, lambda _: ("rác", 0.9)) == ()
    assert roof_labels(page.image, lambda _: ("i = 30°", 0.2)) == ()
    assert {label.text for label in roof_labels(page.image, lambda _: ("i = 2%", 0.9))} == {"i = 2%"}
    assert [label.text for label in roof_labels(page.image, lambda _: ("+3.300", 0.9))] == ["+3.300"]
    edge = RoofDrawing()
    edge.arrow((3000, -6350), (0, -1))
    assert roof_labels(edge.image, lambda _: ("i = 30°", 0.9)) == ()


def test_detector_level_that_disagrees_is_replaced() -> None:
    """Cốt của bộ dò ở đúng ô nhãn mà khác trị số bị bỏ, trừ khi nó chắc hơn thì
    nhãn theo nó; cùng trị số, chữ khác chỗ và chữ không phải số thì giữ."""
    label = _text("+6.900 mép mái", (100, 100, 170, 126))
    sure = _text("+5.900", (102, 104, 168, 124)).model_copy(update={"confidence": 0.95})
    assert [text.text for text in with_roof_labels([sure], [label])] == ["+5.900 mép mái"]
    wrong, same = _text("1+0.900", (102, 104, 168, 124)), _text("+6.900", (102, 104, 168, 124))
    far, word = _text("+0.900", (500, 100, 570, 126)), _text("mép mái", (102, 110, 168, 124))
    assert with_roof_labels([wrong, same, far, word], [label]) == (same, far, word, label)
    assert with_roof_labels([wrong], [_text("i = 30°", (100, 100, 170, 126))])[0] == wrong
