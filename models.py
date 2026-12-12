from typing import Any, Literal, Optional
from pydantic import BaseModel


class CountConfig(BaseModel):
    mode: Literal["crop_icon", "ocr_char"] = "crop_icon"
    icon_hash: Optional[str] = None


class TemplateConfig(BaseModel):
    zip_hash: Optional[str] = None


class CandidateConfig(BaseModel):
    candidates_hash: Optional[str] = None


class RoiItem(BaseModel):
    label: str = ""
    type: str = "text"
    x: int
    y: int
    w: int
    h: int
    x_pct: Optional[float] = None
    y_pct: Optional[float] = None
    w_pct: Optional[float] = None
    h_pct: Optional[float] = None
    bg_color: Optional[str] = None  # None または "" の場合は自動（四隅参照）、指定時は "#RRGGBB"
    frame_color: Optional[str] = None  # None または "" の場合は未指定、指定時は "#RRGGBB"
    count_config: Optional[dict[str, Any]] = None
    template_config: Optional[dict[str, Any]] = None
    candidate_config: Optional[dict[str, Any]] = None


class TestImageRunRequest(BaseModel):
    image_hash: str
    rois: list[RoiItem]


class PresetRoiItem(BaseModel):
    x_pct: float
    y_pct: float
    w_pct: float
    h_pct: float
    label: str
    color: str
    type: str


class PresetSaveRequest(BaseModel):
    name: str
    source_width: int
    source_height: int
    aspect_ratio: float
    rois: list[PresetRoiItem]


class RoiUpdateRequest(BaseModel):
    x: int
    y: int
    w: int
    h: int
    x_pct: Optional[float] = None
    y_pct: Optional[float] = None
    w_pct: Optional[float] = None
    h_pct: Optional[float] = None