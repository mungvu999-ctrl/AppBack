"""Tiền xử lý trang của `start` (B5-06a [6] bước 2-3): chọn đường, dựng/nắn trang, đo.

`choose_path` là hàm thuần trên dữ kiện GD1 đọc dưới khoá; `prepare_page` chạy **ngoài**
session (K36): đọc bản gốc hoặc `pages/{i}.png`, dựng, nắn, `assess`, ghi trang mới.
Mọi xử lý ảnh qua B2-05a có `max_pixels` (K13), chạy trên `asyncio.to_thread`;
`VisionError(code)` → `PermanentError(code)`; loại tệp lạ → `PermanentError("FILE_TYPE_MISMATCH")`.
KHUNG của nhánh prep: việc B viết thân (được thêm hàm riêng, không đổi các chữ ký dưới).
"""

import asyncio
import logging
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from typing import Any, Final, Literal

import pypdfium2 as pdfium  # type: ignore[import-untyped]  # pypdfium2 5.13 không có py.typed

from apps.api.drawings.drawings import new_page_key
from apps.api.quality.assessments import AssessmentRow, Corners
from apps.worker.pipeline_orchestrate.settings import OrchestrateSettings
from packages.core.clock import Clock
from packages.core.error_codes import FILE_TYPE_MISMATCH, IMAGE_TOO_LARGE, NOT_FOUND
from packages.db.models.drawings import DrawingRow
from packages.messaging.tasks import PermanentError
from packages.ml_contracts.payloads import PAGE_VECTORS_NAME, PAGE_VECTORS_STEP
from packages.storage import keys
from packages.storage.port import ObjectStorage, read_all_capped
from packages.vision.preprocess import (
    Homography,
    Quad,
    RgbImage,
    VisionError,
    effective_dpi,
    encode_png,
    find_frame,
    load_raster,
    pdf_page_size_pt,
    quad_from_ratios,
    quad_to_ratios,
    rectify,
    render_pdf_page,
)
from packages.vision.preprocess.pdf import POINTS_PER_INCH
from packages.vision.preprocess.pdf_vector import PdfPageVectors, pdf_page_vectors
from packages.vision.preprocess.sheet import drawing_quad
from packages.vision.quality.assess import QualityReport, assess
from packages.vision.walls.pdf_walls import VECTORS_MAX_BYTES, pixel_vectors

PathKind = Literal["reuse", "user", "auto"]

_log: Final = logging.getLogger(__name__)

PNG_CONTENT_TYPE: Final = "image/png"
MM_PER_INCH: Final = 25.4
_RASTER_KINDS: Final = frozenset({"png", "jpeg"})


@dataclass(frozen=True, slots=True)
class PageSource:
    """Dữ kiện lượt tải GD1 đọc dưới khoá — đủ để việc chậm chạy không cần session.

    `kind` là `uploads.sniffed_kind` (`"pdf"`, `"png"`, `"jpeg"`; khác → `FILE_TYPE_MISMATCH`);
    `level_id` là id công khai của tầng (khoá storage dùng nó, không dùng `floor_pk`).
    `crop` là `uploads.crop_corners` (vùng của tầng trên tờ nhiều mặt bằng), `None` = cả trang.
    """

    run_id: str
    project_id: str
    level_id: str
    upload_id: str
    page_index: int
    original_key: str | None
    kind: str | None
    crop: Corners | None = None


@dataclass(frozen=True, slots=True)
class PagePlan:
    """Đường đã chọn ([6] bước 2) cùng dữ kiện riêng của đường đó.

    `reuse`: `reuse_page` = `(page_key, width_px, height_px, px_per_paper_mm)` của bản vẽ hiện có, không xử lý ảnh.
    `user`: `corners` = góc người dùng (tỉ lệ theo trang chưa nắn). `auto`: `corners` = `None`.
    """

    source: PageSource
    kind: PathKind
    corners: Corners | None = None
    reuse_page: tuple[str, int, int, float | None] | None = None


@dataclass(frozen=True, slots=True)
class PreparedPage:
    """Trang cho GD2 và `queue_infer`.

    `homography` (dạng `Homography.to_json()`), `report` là `None` chỉ ở đường `reuse` (GD2
    không ghi `drawings`/đo). `created_key`: khoá trang **mới** lượt này ghi (`new_page_key`) để
    GD2 xoá khi hỏng; không bao giờ là `pages/{i}.png`. `px_per_paper_mm` theo [6] bước 3.
    `vectors_key`: `vectors.json` (nét PDF theo px trang này, `PageVectors`) khi trang là PDF vector
    — bước tường đọc nó thay vì vector hoá mặt nạ (UX41 B1).
    """

    page_key: str
    width_px: int
    height_px: int
    px_per_paper_mm: float | None
    homography: Mapping[str, Any] | None
    corners: Corners | None
    report: QualityReport | None
    created_key: str | None
    vectors_key: str | None = None


@dataclass(frozen=True, slots=True)
class _Base:
    """Trang **chưa nắn** vừa dựng xong cùng dữ kiện chỉ pha dựng biết.

    `size_pt` là khổ trang của bản gốc PDF, mọi loại tệp khác `None` — vì `px_per_paper_mm` chỉ đo
    được khi biết khổ giấy thật ([6] bước 3). `vectors` cùng điều kiện: nét vector của trang đó
    (point hiển thị), đọc khi còn giữ bản PDF.
    """

    page: RgbImage
    size_pt: tuple[float, float] | None
    vectors: PdfPageVectors | None = None


@dataclass(frozen=True, slots=True)
class _Finished:
    """Trang cuối (đã nắn hoặc giữ nguyên) sau `rectify`, `assess`, `encode_png`.

    `png` là `None` ở đường (iii) không tìm được khung: trang cuối chính là `upload_page` đã
    ghi nên lượt này không sinh trang mới. `quad_scale` là `k` của [6] bước 3 (1,0 với `identity`).
    """

    homography: Homography
    report: QualityReport
    png: bytes | None
    quad_scale: float


def choose_path(source: PageSource, drawing: DrawingRow | None, assessment: AssessmentRow | None) -> PagePlan:
    """Chọn (i) dùng lại / (ii) góc người dùng / (iii) tự động theo [6] bước 2 (#31/#32).

    Bản vẽ của lượt tải **khác** (upload mới trên tầng đã nắn tay) luôn về (iii): góc và báo cáo
    cũ đo trên trang khác nên áp lại sẽ nắn sai.
    Lượt tải có `crop` (MULTI-FLOOR-01) thì mọi chỗ lẽ ra về (iii) đi (ii) với góc vùng cắt: nắn trục
    thẳng là cắt pixel đúng vùng, và góc lưu lại là góc vùng cắt nên #31 sau đó ghép đúng.
    """
    fallback = PagePlan(source=source, kind="auto")
    if source.crop is not None:
        fallback = PagePlan(source=source, kind="user", corners=source.crop)
    if drawing is None or drawing.upload_id != source.upload_id or assessment is None:
        return fallback
    if assessment.drawing_id == drawing.id and assessment.report.get("pageKey") == drawing.page_key:
        reuse = (drawing.page_key, drawing.width_px, drawing.height_px, drawing.px_per_paper_mm)
        return PagePlan(source=source, kind="reuse", reuse_page=reuse)
    if assessment.corners:
        return PagePlan(source=source, kind="user", corners=assessment.corners)
    return fallback


async def _offload[ResultT](fn: Callable[[], ResultT]) -> ResultT:
    """Chạy việc ảnh trên luồng riêng (K36); `VisionError` → `PermanentError` cùng mã ([6] bước 3)."""
    try:
        return await asyncio.to_thread(fn)
    except VisionError as exc:
        raise PermanentError(exc.code) from exc


async def _read_capped(storage: ObjectStorage, key: str, *, max_bytes: int) -> bytes:
    """Đọc cả object nhưng dừng ngay khi vượt `max_bytes` (K13) → `PermanentError("IMAGE_TOO_LARGE")`."""
    return await read_all_capped(
        storage, key, max_bytes=max_bytes, too_large=lambda: PermanentError(IMAGE_TOO_LARGE.code)
    )


def _page_vectors_or_none(data: bytes, page_index: int) -> PdfPageVectors | None:
    """Nét vector của trang, hay `None` khi PDFium không đọc được nét/chữ (UX41 B1).

    Nét PDF chỉ là đường tốt hơn cho bước tường: lỗi đọc nét không được làm hỏng trang mà
    `render_pdf_page` vẫn dựng được. Log cảnh báo không mang khoá object hay đường tệp.
    """
    try:
        return pdf_page_vectors(data, page_index)
    except (VisionError, pdfium.PdfiumError) as exc:
        _log.warning("preprocess_vectors_unreadable", extra={"page_index": page_index, "reason": type(exc).__name__})
        return None


def _pdf_facts(data: bytes, page_index: int) -> tuple[tuple[float, float], PdfPageVectors | None]:
    """`(khổ trang, nét vector)` của trang PDF, không dựng ảnh. Chạy trong `asyncio.to_thread`."""
    return pdf_page_size_pt(data, page_index), _page_vectors_or_none(data, page_index)


def _render_base(data: bytes, kind: str, page_index: int, settings: OrchestrateSettings) -> tuple[_Base, bytes]:
    """Bản gốc → trang chưa nắn + PNG để ghi lên `upload_page`; PDF kèm khổ trang và nét vector.

    Khổ trang và nét PDF đọc ngay ở đây (cả hai không dựng ảnh) để `px_per_paper_mm` và
    `vectors.json` không phải giữ `data` sống qua các pha sau. Chạy trong `asyncio.to_thread`.
    """
    limit = settings.pipeline_max_pixels
    if kind == "pdf":
        size_pt, vectors = _pdf_facts(data, page_index)
        page = render_pdf_page(data, page_index, dpi=settings.pipeline_pdf_dpi, max_pixels=limit)
        return _Base(page=page, size_pt=size_pt, vectors=vectors), encode_png(page)
    page = load_raster(data, max_pixels=limit)
    return _Base(page=page, size_pt=None), encode_png(page)


def _quad_scale(homography: Homography, quad: Quad) -> float:
    """`k` của [6] bước 3: pixel trang nắn trên pixel cạnh trên/dưới dài nhất của `quad` nguồn.

    Chỉ đường (ii)/(iii) có khung gọi tới; đường giữ nguyên trang dùng thẳng 1,0 trong `_finish`.
    """
    top_left, top_right, bottom_right, bottom_left = quad.points
    return homography.width_px / max(math.dist(top_right, top_left), math.dist(bottom_right, bottom_left))


def _finish(page: RgbImage, quad: Quad | None, settings: OrchestrateSettings) -> _Finished:
    """Nắn (nếu có `quad`), đo chất lượng, mã hoá PNG trang mới. Chạy trong `asyncio.to_thread`.

    `quad is None` giữ nguyên trang: `Homography.identity` và `png=None` vì trang cuối đã nằm
    trong kho ở khoá `upload_page`. Bỏ tham chiếu ảnh nguồn ngay sau `rectify` để đỉnh bộ nhớ
    không giữ cùng lúc trang chưa nắn, trang nắn và PNG.
    """
    if quad is None:
        return _Finished(Homography.identity(page.width_px, page.height_px), assess(page), None, 1.0)
    result = rectify(page, quad, max_pixels=settings.pipeline_max_pixels)
    del page
    final = result.image
    return _Finished(result.homography, assess(final), encode_png(final), _quad_scale(result.homography, quad))


async def _stored_pdf_facts(
    source: PageSource, *, storage: ObjectStorage, settings: OrchestrateSettings
) -> tuple[tuple[float, float] | None, PdfPageVectors | None]:
    """`_pdf_facts` đọc lại từ bản gốc khi trang đã dựng ở lượt trước (NO-1187); không phải PDF → `(None, None)`.

    Trang đã có sẵn nên bản gốc vắng, quá trần hay hỏng chỉ mất tỉ số giấy như trước, không làm hỏng lượt.
    Lỗi kho tạm thời vẫn lan ra để task thử lại.
    """
    if source.kind != "pdf" or source.original_key is None:
        return None, None
    try:
        data = await read_all_capped(
            storage,
            source.original_key,
            max_bytes=settings.pipeline_original_max_bytes,
            too_large=lambda: PermanentError(IMAGE_TOO_LARGE.code),
            on_missing=lambda: PermanentError(NOT_FOUND.code),
        )
        return await _offload(partial(_pdf_facts, data, source.page_index))
    except PermanentError as exc:
        _log.warning("preprocess_paper_size_unreadable", extra={"run_id": source.run_id, "code": exc.code})
        return None, None


async def _load_base(plan: PagePlan, *, storage: ObjectStorage, settings: OrchestrateSettings) -> tuple[_Base, str]:
    """Trang chưa nắn của `plan` và khoá `upload_page` của nó; ghi trang lên kho nếu vừa dựng.

    `upload_page` đã có (lượt trước, hay #31 sau ML) → đọc lại nó, không dựng lại và không ghi;
    khổ giấy và nét PDF đọc lại từ bản gốc (`_stored_pdf_facts`). Loại tệp ngoài `pdf|png|jpeg` (kể cả thiếu
    `original_key`) → `PermanentError("FILE_TYPE_MISMATCH")`.
    """
    source = plan.source
    page_key = keys.upload_page(source.project_id, source.level_id, source.upload_id, source.page_index)
    if await storage.stat(page_key) is not None:
        stored = await _read_capped(storage, page_key, max_bytes=settings.pipeline_page_max_bytes)
        page = await _offload(partial(load_raster, stored, max_pixels=settings.pipeline_max_pixels))
        size_pt, vectors = await _stored_pdf_facts(source, storage=storage, settings=settings)
        return _Base(page=page, size_pt=size_pt, vectors=vectors), page_key
    kind = source.kind
    if source.original_key is None or kind is None or (kind != "pdf" and kind not in _RASTER_KINDS):
        raise PermanentError(FILE_TYPE_MISMATCH.code)
    data = await _read_capped(storage, source.original_key, max_bytes=settings.pipeline_original_max_bytes)
    base, png = await _offload(partial(_render_base, data, kind, source.page_index, settings))
    del data
    await storage.put(page_key, png, content_type=PNG_CONTENT_TYPE, max_bytes=settings.pipeline_page_max_bytes)
    return base, page_key


def _source_quad(plan: PagePlan, page: RgbImage) -> Quad | None:
    """`quad` nguồn của đường (ii)/(iii); `None` nghĩa là giữ nguyên trang ([6] bước 2).

    Có `corners` (chỉ đường (ii) mang) → dùng góc người dùng, không đổi gì. Không thì đi tìm khung
    (iii) rồi thu về vùng vẽ (`drawing_quad`: bỏ khung tên và nét viền, kể cả khi không thấy khung).
    """
    if plan.corners is not None:
        return quad_from_ratios(plan.corners, page.width_px, page.height_px)
    return drawing_quad(page, find_frame(page))


def _page_dpi(page: RgbImage, size_pt: tuple[float, float], settings: OrchestrateSettings) -> float:
    """DPI thật của trang chưa nắn: theo cấu hình nếu khớp khổ ảnh, không thì đo từ chính ảnh.

    Trang đọc lại từ kho có thể đã dựng ở DPI hay trần điểm ảnh cũ (NO-1187).
    """
    dpi = effective_dpi(*size_pt, settings.pipeline_pdf_dpi, settings.pipeline_max_pixels)
    measured = page.width_px * POINTS_PER_INCH / size_pt[0]
    # Dựng và thu về trần làm tròn vài pixel: trong mức đó số của cấu hình chính xác hơn số đo.
    return dpi if abs(measured - dpi) * size_pt[0] <= 2 * POINTS_PER_INCH else measured


def _corners_of(plan: PagePlan, quad: Quad | None, page: RgbImage) -> Corners | None:
    """Góc lưu vào `quality_assessments`: giữ góc người dùng ở (ii), đổi khung tìm được sang tỉ lệ ở (iii)."""
    if plan.kind == "user":
        return plan.corners
    return None if quad is None else quad_to_ratios(quad, page.width_px, page.height_px)


async def _put_rectified_page(
    plan: PagePlan, png: bytes, *, storage: ObjectStorage, settings: OrchestrateSettings, clock: Clock
) -> str:
    """Ghi trang đã nắn vào một khoá **mới** (`new_page_key`) và trả khoá đó.

    Khoá mới mỗi lượt nên URL ký của trang cũ không bao giờ trỏ vào ảnh khác (W23); GD2 xoá
    khoá này khi lượt bị thay.
    """
    source = plan.source
    key = new_page_key(
        project_id=source.project_id,
        level_id=source.level_id,
        upload_id=source.upload_id,
        page_index=source.page_index,
        clock=clock,
    )
    await storage.put(key, png, content_type=PNG_CONTENT_TYPE, max_bytes=settings.pipeline_page_max_bytes)
    return key


def _vectors_json(vectors: PdfPageVectors, homography: Homography, px_per_paper_mm: float) -> bytes | None:
    """`vectors.json` của trang cuối, hay `None` khi trang không phải PDF vector. Chạy trong `asyncio.to_thread`."""
    page_vectors = pixel_vectors(vectors, homography, px_per_paper_mm=px_per_paper_mm)
    return None if page_vectors is None else page_vectors.to_json()


async def _put_vectors(
    plan: PagePlan,
    vectors: PdfPageVectors | None,
    homography: Homography,
    px_per_paper_mm: float | None,
    *,
    storage: ObjectStorage,
) -> str | None:
    """Ghi nét PDF theo px trang cuối vào `runs/{run}/preprocess/vectors.json`; trả khoá, hay `None`.

    Khoá cố định theo lượt nên giao lặp ghi đè cùng bytes (J06) và payload ML kiểm được nó ở chiều
    ngược lại (`InferStepPayload.vectors_key`). Không phải PDF, hay PDF quét → `None`.
    """
    if vectors is None or px_per_paper_mm is None:
        return None
    data = await _offload(partial(_vectors_json, vectors, homography, px_per_paper_mm))
    if data is None:
        return None
    source = plan.source
    key = keys.run_artifact(
        source.project_id, source.level_id, source.upload_id, source.run_id, PAGE_VECTORS_STEP, PAGE_VECTORS_NAME
    )
    await storage.put(key, data, content_type="application/json", max_bytes=VECTORS_MAX_BYTES)
    return key


async def prepare_page(
    plan: PagePlan, *, storage: ObjectStorage, settings: OrchestrateSettings, clock: Clock
) -> PreparedPage:
    """Việc chậm của [6] bước 3 cho `plan`; không mở session, không ghi DB.

    Đường (i) trả ngay trang của bản vẽ hiện có, không chạm kho. Các đường khác dựng trang chưa
    nắn, chọn `quad`, nắn, đo, ghi trang mới; `px_per_paper_mm` chỉ có với PDF.
    """
    if plan.reuse_page is not None:  # chỉ đường (i) mang `reuse_page`
        key, width_px, height_px, paper = plan.reuse_page
        return PreparedPage(
            page_key=key,
            width_px=width_px,
            height_px=height_px,
            px_per_paper_mm=paper,
            homography=None,
            report=None,
            corners=None,
            created_key=None,
        )
    base, page_key = await _load_base(plan, storage=storage, settings=settings)
    page, size_pt, vectors = base.page, base.size_pt, base.vectors
    del base  # bỏ tham chiếu cuối tới PNG trang chưa nắn trước khi cấp phát trang nắn
    quad = await _offload(partial(_source_quad, plan, page))
    corners = _corners_of(plan, quad, page)
    dpi = None if size_pt is None else _page_dpi(page, size_pt, settings)
    done = await _offload(partial(_finish, page, quad, settings))
    del page
    created_key = None
    if done.png is not None:
        created_key = await _put_rectified_page(plan, done.png, storage=storage, settings=settings, clock=clock)
    px_per_paper_mm = None if dpi is None else dpi / MM_PER_INCH * done.quad_scale
    vectors_key = await _put_vectors(plan, vectors, done.homography, px_per_paper_mm, storage=storage)
    return PreparedPage(
        page_key=created_key or page_key,
        width_px=done.homography.width_px,
        height_px=done.homography.height_px,
        px_per_paper_mm=px_per_paper_mm,
        homography=done.homography.to_json(),
        corners=corners,
        report=done.report,
        created_key=created_key,
        vectors_key=vectors_key,
    )
