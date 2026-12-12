from dataclasses import dataclass
import os

import cv2
import numpy as np
import pytesseract
from difflib import SequenceMatcher
from pathlib import Path
import re
import unicodedata

from config import (
    BG_COLOR_TOLERANCE,
    BG_TRIM_TOLERANCE,
    CANDIDATE_MIN_RATIO,
    FRAME_COLOR_TOLERANCE,
    ICON_BG_TOLERANCE,
    ICON_MATCH_THRESHOLD,
    ICON_MIN_CENTER_DIST_RATIO,
    ICON_SCALES,
    OCR_LOW_CONFIDENCE_THRESHOLD,
    OCR_RESIZE_SCALE,
    TEMPLATE_MATCH_THRESHOLD,
)

# Windows環境でTesseractのパスが必要な場合は以下のコメントアウトを解除してください
if os.name == "nt":
    win_tesseract = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
    if os.path.exists(win_tesseract):
        pytesseract.pytesseract.tesseract_cmd = win_tesseract
else:
    # Linux / Colab では PATH 上の tesseract（通常 /usr/bin/tesseract）を優先
    linux_tesseract = shutil.which("tesseract")
    if linux_tesseract:
        pytesseract.pytesseract.tesseract_cmd = linux_tesseract


# =====================================================================
# 1. 背景色解決・矩形トリミング・前景マスク生成
# =====================================================================

def _hex_to_bgr(hex_color: str | None) -> np.ndarray | None:
    s = (hex_color or "").strip().lstrip("#")
    if len(s) != 6:
        return None
    try:
        r = int(s[0:2], 16)
        g = int(s[2:4], 16)
        b = int(s[4:6], 16)
        return np.array([b, g, r], dtype=np.float32)
    except ValueError:
        return None


def _extract_corner_bg_color(bgr_img: np.ndarray) -> np.ndarray:
    h, w = bgr_img.shape[:2]
    pad_y = max(1, min(3, h // 6))
    pad_x = max(1, min(3, w // 6))
    corners = [
        bgr_img[0:pad_y, 0:pad_x],
        bgr_img[0:pad_y, max(0, w - pad_x) : w],
        bgr_img[max(0, h - pad_y) : h, 0:pad_x],
        bgr_img[max(0, h - pad_y) : h, max(0, w - pad_x) : w],
    ]
    samples = np.concatenate([c.reshape(-1, 3) for c in corners], axis=0).astype(np.float32)
    return np.median(samples, axis=0)


def resolve_bg_color_bgr(crop_bgr: np.ndarray, bg_color_hex: str | None) -> np.ndarray:
    parsed = _hex_to_bgr(bg_color_hex)
    if parsed is not None:
        return parsed
    return _extract_corner_bg_color(crop_bgr)


def trim_to_bg_region(
    crop_bgr: np.ndarray,
    bg_bgr: np.ndarray,
    bg_tolerance: float = BG_TRIM_TOLERANCE,
) -> np.ndarray:
    """選択範囲が背景領域より広い場合、背景色の最大連結領域に合わせて四角に切り取る。"""
    h, w = crop_bgr.shape[:2]
    if h < 4 or w < 4:
        return crop_bgr

    diff = np.linalg.norm(crop_bgr.astype(np.float32) - bg_bgr, axis=2)
    bg_mask = (diff <= bg_tolerance).astype(np.uint8)

    if int(np.sum(bg_mask)) < max(8, int(h * w * 0.05)):
        return crop_bgr

    kernel = np.ones((3, 3), np.uint8)
    closed = cv2.morphologyEx(bg_mask, cv2.MORPH_CLOSE, kernel)

    num_labels, _, stats, _ = cv2.connectedComponentsWithStats(closed, connectivity=8)
    if num_labels <= 1:
        return crop_bgr

    best_idx = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    bx = int(stats[best_idx, cv2.CC_STAT_LEFT])
    by = int(stats[best_idx, cv2.CC_STAT_TOP])
    bw = int(stats[best_idx, cv2.CC_STAT_WIDTH])
    bh = int(stats[best_idx, cv2.CC_STAT_HEIGHT])

    if bw < 4 or bh < 4:
        return crop_bgr

    return crop_bgr[by : by + bh, bx : bx + bw]


def _contrast_binarize_bgr(
    bgr_img: np.ndarray,
    bg_bgr: np.ndarray,
    contrast_gain: float = 2.6,
    bg_softness: float = 28.0,
) -> tuple[np.ndarray, np.ndarray]:
    """
    背景色からの色差・輝度差でコントラストを強め、
    白背景(255)に黒文字(0)を浮かせる二値化BGR画像と前景マスクを返す。
    """
    if bgr_img is None or bgr_img.size == 0:
        return bgr_img, np.zeros((0, 0), dtype=np.float32)

    img_f = bgr_img.astype(np.float32)
    color_dist = np.linalg.norm(img_f - bg_bgr, axis=2)
    fg_weight = np.clip((color_dist - bg_softness * 0.5) / max(bg_softness, 1.0), 0.0, 1.0)

    gray = cv2.cvtColor(bgr_img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    bg_gray = float(np.dot(bg_bgr, np.array([0.114, 0.587, 0.299], dtype=np.float32)))

    if float(np.sum(fg_weight)) > 1e-3:
        fg_mean_gray = float(np.sum(gray * fg_weight) / np.sum(fg_weight))
    else:
        fg_mean_gray = float(np.mean(gray))

    if fg_mean_gray >= bg_gray:
        rel = np.clip((gray - bg_gray) / 120.0, 0.0, 1.0)
        strength = np.maximum(fg_weight * 0.7, rel)
    else:
        rel = np.clip((bg_gray - gray) / 120.0, 0.0, 1.0)
        strength = np.maximum(fg_weight * 0.7, rel)

    boosted = np.clip((strength - 0.35) * contrast_gain + 0.5, 0.0, 1.0)
    ocr_gray = np.clip((1.0 - boosted) * 255.0, 0, 255).astype(np.uint8)
    ocr_gray = cv2.medianBlur(ocr_gray, 3)
    _, binary = cv2.threshold(ocr_gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

    out_bgr = cv2.cvtColor(binary, cv2.COLOR_GRAY2BGR)
    fg_mask = (binary < 128).astype(np.float32)
    return out_bgr, fg_mask


def prepare_roi_for_recognition(
    crop_bgr: np.ndarray,
    bg_color_hex: str | None = None,
    bg_tolerance: float = BG_COLOR_TOLERANCE,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    二値化や強引な背景除去は行わず、元画像をそのまま活かす。
    bg_color_hex が指定されている場合のみ、その色との差分から参考マスクを作る。
    """
    if crop_bgr is None or crop_bgr.size == 0:
        empty_mask = np.zeros((0, 0), dtype=np.float32)
        return crop_bgr, crop_bgr, empty_mask

    parsed = _hex_to_bgr(bg_color_hex)
    if parsed is not None:
        diff = np.linalg.norm(crop_bgr.astype(np.float32) - parsed, axis=2)
        fg_mask = (diff > bg_tolerance).astype(np.float32)
    else:
        fg_mask = np.ones(crop_bgr.shape[:2], dtype=np.float32)

    # 切り抜きや二値化で文字が欠けるのを防ぐため、そのままの画像を渡す
    return crop_bgr, crop_bgr, fg_mask


# =====================================================================
# 2. アイコンテンプレートカウント（4隅透過マスク + マスク付きNCC）
# =====================================================================

def create_corner_transparent_icon(
    icon_bgr: np.ndarray,
    bg_tolerance: float = ICON_BG_TOLERANCE,
) -> tuple[np.ndarray, np.ndarray]:
    h, w = icon_bgr.shape[:2]
    bg_color = _extract_corner_bg_color(icon_bgr)

    diff = np.linalg.norm(icon_bgr.astype(np.float32) - bg_color, axis=2)
    opaque_bool = diff > bg_tolerance
    if not np.any(opaque_bool):
        opaque_bool = np.ones((h, w), dtype=bool)

    alpha = np.where(opaque_bool, 255, 0).astype(np.uint8)
    bgra = np.dstack([icon_bgr, alpha])
    return bgra, opaque_bool.astype(np.float32)


def _masked_ncc_scores(
    crop_gray: np.ndarray,
    tmpl_gray: np.ndarray,
    mask: np.ndarray,
    valid_crop_mask: np.ndarray | None = None,
) -> np.ndarray:
    th, tw = tmpl_gray.shape[:2]
    ch, cw = crop_gray.shape[:2]
    out_h = ch - th + 1
    out_w = cw - tw + 1
    if out_h <= 0 or out_w <= 0:
        return np.zeros((0, 0), dtype=np.float32)

    m = cv2.resize((mask > 0.5).astype(np.float32), (tw, th), interpolation=cv2.INTER_NEAREST)
    m = (m >= 0.5).astype(np.float32)
    m_sum = float(np.sum(m))
    if m_sum <= 1e-6:
        return np.zeros((out_h, out_w), dtype=np.float32)

    t = tmpl_gray.astype(np.float32)
    t_mean = float(np.sum(t * m) / m_sum)
    t_zero = (t - t_mean) * m
    t_norm = float(np.sqrt(np.sum(t_zero * t_zero)))
    if t_norm <= 1e-6:
        return np.zeros((out_h, out_w), dtype=np.float32)

    c = crop_gray.astype(np.float32)
    if valid_crop_mask is not None and valid_crop_mask.shape[:2] == (ch, cw):
        cm_base = (valid_crop_mask > 0.5).astype(np.float32)
    else:
        cm_base = np.ones((ch, cw), dtype=np.float32)

    c_eff = c * cm_base
    sum_c = cv2.boxFilter(c_eff, ddepth=cv2.CV_32F, ksize=(tw, th), normalize=False)[th - 1 : ch, tw - 1 : cw]
    sum_c2 = cv2.boxFilter(c_eff * c_eff, ddepth=cv2.CV_32F, ksize=(tw, th), normalize=False)[th - 1 : ch, tw - 1 : cw]
    sum_m = cv2.boxFilter(cm_base, ddepth=cv2.CV_32F, ksize=(tw, th), normalize=False)[th - 1 : ch, tw - 1 : cw]

    valid_coverage = sum_m / float(max(1, tw * th))
    c_mean = np.where(sum_m > 1e-6, sum_c / np.maximum(sum_m, 1e-6), 0.0)
    c_var = np.maximum(0.0, (sum_c2 / np.maximum(sum_m, 1e-6)) - (c_mean * c_mean))
    c_norm = np.sqrt(c_var * np.maximum(sum_m, 1e-6))

    num = cv2.filter2D(c_eff, ddepth=cv2.CV_32F, kernel=t_zero, borderType=cv2.BORDER_CONSTANT)
    sy = th // 2
    sx = tw // 2
    num_crop = num[sy : sy + out_h, sx : sx + out_w]

    denom = c_norm * t_norm
    valid_cond = (denom > 1e-6) & (valid_coverage >= 0.3)
    score = np.where(valid_cond, num_crop / np.maximum(denom, 1e-6), -1.0)

    return score.astype(np.float32)


def count_by_icon_template(
    crop_bgr: np.ndarray,
    icon_bgr: np.ndarray,
    fg_mask: np.ndarray | None = None,
    match_threshold: float = ICON_MATCH_THRESHOLD,
    min_center_dist_ratio: float = ICON_MIN_CENTER_DIST_RATIO,
    bg_tolerance: float = ICON_BG_TOLERANCE,
    scales: tuple[float, ...] = ICON_SCALES,
) -> int:
    if crop_bgr is None or icon_bgr is None or crop_bgr.size == 0 or icon_bgr.size == 0:
        return 0

    ch, cw = crop_bgr.shape[:2]
    ih, iw = icon_bgr.shape[:2]

    _, base_mask = create_corner_transparent_icon(icon_bgr, bg_tolerance=bg_tolerance)
    crop_gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
    icon_gray = cv2.cvtColor(icon_bgr, cv2.COLOR_BGR2GRAY)

    resized_fg_mask = None
    if fg_mask is not None and fg_mask.size > 0:
        resized_fg_mask = cv2.resize(fg_mask.astype(np.float32), (cw, ch), interpolation=cv2.INTER_NEAREST)

    all_candidates = []
    for sc in scales:
        sw = max(6, int(round(iw * sc)))
        sh = max(6, int(round(ih * sc)))
        if sw > cw or sh > ch:
            continue

        interp = cv2.INTER_AREA if sc < 1.0 else cv2.INTER_CUBIC
        resized_gray = cv2.resize(icon_gray, (sw, sh), interpolation=interp)
        resized_mask = cv2.resize(base_mask, (sw, sh), interpolation=cv2.INTER_NEAREST)
        resized_mask = (resized_mask >= 0.5).astype(np.float32)

        score_map = _masked_ncc_scores(crop_gray, resized_gray, resized_mask, valid_crop_mask=resized_fg_mask)
        if score_map.size == 0 or float(np.max(score_map)) < match_threshold:
            continue

        dilated = cv2.dilate(score_map, np.ones((3, 3), np.uint8))
        peak_mask = (score_map >= match_threshold) & (score_map >= dilated - 1e-6)
        ys, xs = np.where(peak_mask)

        for x, y in zip(xs, ys):
            cx = float(x) + sw / 2.0
            cy = float(y) + sh / 2.0
            eff_size = min(sw, sh)
            all_candidates.append((float(score_map[y, x]), cx, cy, eff_size))

    if not all_candidates:
        return 0

    all_candidates.sort(key=lambda item: item[0], reverse=True)
    accepted = []
    for sc_val, cx, cy, eff_size in all_candidates:
        min_dist = max(4.0, eff_size * min_center_dist_ratio)
        min_dist_sq = min_dist * min_dist
        if not any(((cx - acx) ** 2 + (cy - acy) ** 2) < min_dist_sq for _, acx, acy, _ in accepted):
            accepted.append((sc_val, cx, cy, eff_size))

    return len(accepted)


# =====================================================================
# 3. OCR実行（前処理＋信頼度算出）
# =====================================================================

def _preprocess_for_ocr(crop_img: np.ndarray, roi_type: str, scale: int = OCR_RESIZE_SCALE) -> np.ndarray:
    h, w = crop_img.shape[:2]
    interp = cv2.INTER_CUBIC if roi_type == "digits" else cv2.INTER_LANCZOS4
    enlarged = cv2.resize(crop_img, (w * scale, h * scale), interpolation=interp)
    return cv2.cvtColor(enlarged, cv2.COLOR_BGR2GRAY)


def perform_ocr_with_confidence(crop_img, roi_type: str):
    """
    OCR結果に加えて、(平均信頼度 0-100, 低信頼度フラグ) を返す。
    """
    height, width = crop_img.shape[:2]
    if height == 0 or width == 0:
        return "", 0.0, True

    processed = _preprocess_for_ocr(crop_img, roi_type)

    if roi_type == "digits":
        lang = "eng"
        config = (
            r"--oem 3 --psm 7 "
            r"-c tessedit_char_whitelist=0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz.,-/"
        )
    else:
        lang = "jpn"
        config = r"--oem 3 --psm 6"

    data = pytesseract.image_to_data(processed, lang=lang, config=config, output_type=pytesseract.Output.DICT)
    words = []
    confs = []
    for raw_text, raw_conf in zip(data.get("text", []), data.get("conf", [])):
        txt = (raw_text or "").strip()
        try:
            conf_val = float(raw_conf)
        except (ValueError, TypeError):
            conf_val = -1.0
        if txt:
            words.append(txt)
            if conf_val >= 0:
                confs.append(conf_val)

    joined_text = " ".join(words) if roi_type == "digits" else "".join(words)
    avg_conf = round(sum(confs) / len(confs), 2) if confs else 0.0
    is_low = (not joined_text) or (avg_conf < OCR_LOW_CONFIDENCE_THRESHOLD)
    return joined_text, avg_conf, is_low


def extract_inside_frame_color(
    crop_bgr: np.ndarray,
    frame_color_hex: str | None,
    color_tolerance: float = FRAME_COLOR_TOLERANCE,
    pad_x: int = 2,
    pad_y: int = 2,
) -> np.ndarray:
    """
    指定したフレーム色（枠線の色）を検出し、その枠の内側にある領域を切り出す。
    - 閉じた枠（T1/T10の丸枠など）: 枠線に囲まれた内側領域を抽出
    - 枠線・帯の境界: フレーム色画素が作る領域の内側を抽出
    """
    if crop_bgr is None or crop_bgr.size == 0:
        return crop_bgr

    frame_bgr = _hex_to_bgr(frame_color_hex)
    if frame_bgr is None:
        return crop_bgr

    h, w = crop_bgr.shape[:2]
    if h < 4 or w < 4:
        return crop_bgr

    # 1. フレーム色マスクを作成し、小さな途切れを埋める
    dist = np.linalg.norm(crop_bgr.astype(np.float32) - frame_bgr, axis=2)
    frame_mask = (dist <= color_tolerance).astype(np.uint8) * 255
    if int(np.sum(frame_mask > 0)) < 8:
        return crop_bgr

    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    frame_closed = cv2.morphologyEx(frame_mask, cv2.MORPH_CLOSE, kernel, iterations=1)

    # 2. 外周から floodFill して「枠の外側」を特定し、反転して「枠線＋枠の内側」を得る
    flood = frame_closed.copy()
    mask_ff = np.zeros((h + 2, w + 2), dtype=np.uint8)
    # 画像外周の画素からフラッドフィル
    for x in range(w):
        if flood[0, x] == 0:
            cv2.floodFill(flood, mask_ff, (x, 0), 128)
        if flood[h - 1, x] == 0:
            cv2.floodFill(flood, mask_ff, (x, h - 1), 128)
    for y in range(h):
        if flood[y, 0] == 0:
            cv2.floodFill(flood, mask_ff, (0, y), 128)
        if flood[y, w - 1] == 0:
            cv2.floodFill(flood, mask_ff, (w - 1, y), 128)

    # flood == 0 の部分が「フレーム色に囲まれた内側（または穴）」
    inside_mask = (flood == 0).astype(np.uint8)

    # 3. 最も広い内側領域（またはフレーム色線に囲まれた中央付近の領域）を選ぶ
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(inside_mask, connectivity=8)
    if num_labels > 1:
        best_idx = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        ix = int(stats[best_idx, cv2.CC_STAT_LEFT])
        iy = int(stats[best_idx, cv2.CC_STAT_TOP])
        iw = int(stats[best_idx, cv2.CC_STAT_WIDTH])
        ih = int(stats[best_idx, cv2.CC_STAT_HEIGHT])

        if iw >= 3 and ih >= 3:
            # 枠線自体の厚み分を少し内側に寄せて、文字が乗る内側矩形にする
            x1 = max(0, ix - pad_x)
            y1 = max(0, iy - pad_y)
            x2 = min(w, ix + iw + pad_x)
            y2 = min(h, iy + ih + pad_y)

            # 内側領域の中でさらに文字（フレーム色と異なる画素）が分布する横幅があれば詰める
            sub_inside = (labels[y1:y2, x1:x2] == best_idx)
            sub_crop = crop_bgr[y1:y2, x1:x2]
            sub_fg = sub_inside & (np.linalg.norm(sub_crop.astype(np.float32) - frame_bgr, axis=2) > color_tolerance)
            cols = np.where(np.any(sub_fg, axis=0))[0]
            if cols.size >= 2:
                fx1 = max(x1, x1 + int(cols[0]) - pad_x)
                fx2 = min(x2, x1 + int(cols[-1]) + 1 + pad_x)
                if fx2 > fx1:
                    x1, x2 = fx1, fx2

            return crop_bgr[y1:y2, x1:x2]

    # 枠が閉じておらず floodFill で内側が孤立しない場合は、フレーム色画素のX範囲を基準に切る
    f_cols = np.where(np.any(frame_closed > 0, axis=0))[0]
    if f_cols.size >= 2:
        x1 = max(0, int(f_cols[0]))
        x2 = min(w, int(f_cols[-1]) + 1)
        if x2 > x1:
            return crop_bgr[:, x1:x2]

    return crop_bgr

def _exact_masked_ncc_max(
    roi_gray: np.ndarray,
    roi_bgr: np.ndarray,
    tmpl_gray: np.ndarray,
    tmpl_bgr: np.ndarray,
    mask: np.ndarray,
    color_weight: float = 0.25,
    color_scale: float = 80.0,
) -> float:
    """
    テンプレートの不透明マスク(mask > 0.5)に対応するROI画素のみで
    正規化相互相関(NCC)を計算し、色差ペナルティを反映した最大スコアを返す。
    """
    th, tw = tmpl_gray.shape[:2]
    ch, cw = roi_gray.shape[:2]
    out_h = ch - th + 1
    out_w = cw - tw + 1
    if out_h <= 0 or out_w <= 0:
        return -1.0

    m_bool = mask > 0.5
    m_f32 = m_bool.astype(np.float32)
    m_sum = float(np.sum(m_f32))
    if m_sum < 4.0:
        return -1.0

    t_vals = tmpl_gray.astype(np.float32)[m_bool]
    t_mean = float(np.mean(t_vals))
    t_diff = t_vals - t_mean
    t_norm = float(np.linalg.norm(t_diff))
    if t_norm <= 1e-6:
        return -1.0
    t_unit = t_diff / t_norm

    t_bgr_vals = tmpl_bgr.astype(np.float32)[m_bool]
    roi_g_f32 = roi_gray.astype(np.float32)
    roi_b_f32 = roi_bgr.astype(np.float32)

    best_score = -1.0
    for y in range(out_h):
        for x in range(out_w):
            patch_g = roi_g_f32[y : y + th, x : x + tw][m_bool]
            p_mean = float(np.mean(patch_g))
            p_diff = patch_g - p_mean
            p_norm = float(np.linalg.norm(p_diff))
            if p_norm <= 1e-6:
                continue

            ncc = float(np.dot(p_diff / p_norm, t_unit))

            if color_weight > 0.0:
                patch_bgr = roi_b_f32[y : y + th, x : x + tw][m_bool]
                bgr_dist = float(np.mean(np.linalg.norm(patch_bgr - t_bgr_vals, axis=1)))
                color_sim = max(0.0, 1.0 - (bgr_dist / max(color_scale, 1e-6)))
                score = (1.0 - color_weight) * ncc + color_weight * color_sim
            else:
                score = ncc

            if score > best_score:
                best_score = score

    return best_score

def _match_single_template_with_alpha(
    roi_gray: np.ndarray,
    roi_bgr: np.ndarray,
    tpl_img: np.ndarray,
    scales: tuple[float, ...] = (0.9, 0.95, 1.0, 1.05, 1.1),
    color_weight: float = 0.25,
    color_scale: float = 80.0,
) -> float:
    if roi_gray is None or roi_gray.size == 0 or tpl_img is None or tpl_img.size == 0:
        return -1.0

    rh, rw = roi_gray.shape[:2]
    has_alpha = tpl_img.ndim == 3 and tpl_img.shape[2] == 4

    if has_alpha:
        bgr = tpl_img[:, :, :3]
        alpha = tpl_img[:, :, 3]
        opaque = alpha > 0
        if not np.any(opaque):
            return -1.0

        ys, xs = np.where(opaque)
        x1, x2 = int(xs.min()), int(xs.max()) + 1
        y1, y2 = int(ys.min()), int(ys.max()) + 1
        tpl_bgr = bgr[y1:y2, x1:x2]
        mask_f32 = (alpha[y1:y2, x1:x2] > 0).astype(np.float32)
        tpl_gray = cv2.cvtColor(tpl_bgr, cv2.COLOR_BGR2GRAY)
    else:
        if tpl_img.ndim == 3:
            tpl_bgr = tpl_img
            tpl_gray = cv2.cvtColor(tpl_img, cv2.COLOR_BGR2GRAY)
        else:
            tpl_gray = tpl_img
            tpl_bgr = cv2.cvtColor(tpl_img, cv2.COLOR_GRAY2BGR)
        mask_f32 = np.ones(tpl_gray.shape[:2], dtype=np.float32)

    th0, tw0 = tpl_gray.shape[:2]
    best_score = -1.0

    for sc in scales:
        tw = max(4, int(round(tw0 * sc)))
        th = max(4, int(round(th0 * sc)))
        if tw > rw or th > rh:
            continue

        interp = cv2.INTER_AREA if sc < 1.0 else cv2.INTER_CUBIC
        resized_gray = cv2.resize(tpl_gray, (tw, th), interpolation=interp)
        resized_bgr = cv2.resize(tpl_bgr, (tw, th), interpolation=interp)
        resized_mask = cv2.resize(mask_f32, (tw, th), interpolation=cv2.INTER_NEAREST)
        resized_mask = (resized_mask >= 0.5).astype(np.float32)
        if float(np.sum(resized_mask)) < 4.0:
            continue

        score = _exact_masked_ncc_max(
            roi_gray=roi_gray,
            roi_bgr=roi_bgr,
            tmpl_gray=resized_gray,
            tmpl_bgr=resized_bgr,
            mask=resized_mask,
            color_weight=color_weight,
            color_scale=color_scale,
        )
        if score > best_score:
            best_score = score

    return best_score

def match_by_zip_templates(
    roi_bgr: np.ndarray,
    templates: dict[str, np.ndarray],
    threshold: float = TEMPLATE_MATCH_THRESHOLD,
) -> tuple[str | None, float]:
    if roi_bgr is None or getattr(roi_bgr, "size", 0) == 0 or not templates:
        return None, 0.0

    roi_color = roi_bgr if roi_bgr.ndim == 3 else cv2.cvtColor(roi_bgr, cv2.COLOR_GRAY2BGR)
    roi_gray = cv2.cvtColor(roi_color, cv2.COLOR_BGR2GRAY)

    best_name: str | None = None
    best_score: float = -1.0

    for tpl_name, tpl_img in templates.items():
        score = _match_single_template_with_alpha(roi_gray, roi_color, tpl_img)
        if score > best_score:
            best_score = score
            best_name = tpl_name

    if best_name is not None and best_score >= threshold:
        return Path(best_name).stem, round(best_score * 100.0, 2)

    return None, round(max(0.0, best_score) * 100.0, 2)

def _normalize_for_candidate_match(text: str, case_insensitive: bool = False) -> str:
    norm = unicodedata.normalize("NFKC", text or "")
    norm = re.sub(r"\s+", "", norm)
    return norm.upper() if case_insensitive else norm


def _prefix_match_len(a: str, b: str) -> int:
    n = min(len(a), len(b))
    cnt = 0
    for i in range(n):
        if a[i] != b[i]:
            break
        cnt += 1
    return cnt
def _parse_candidate_entries(candidates: list[str]) -> tuple[list[str], list[re.Pattern]]:
    fixed: list[str] = []
    patterns: list[re.Pattern] = []

    for raw_line in candidates or []:
        line = (raw_line or "").strip()
        if not line or line.startswith("#"):
            continue

        pattern_str: str | None = None
        if line.startswith("re:"):
            pattern_str = line[3:].strip()
        elif len(line) >= 2 and line.startswith("/") and line.endswith("/"):
            pattern_str = line[1:-1]

        if pattern_str:
            try:
                patterns.append(re.compile(pattern_str, re.IGNORECASE))
                continue
            except re.error:
                pass

        fixed.append(line)

    return fixed, patterns

@dataclass
class _RegexCandidate:
    pattern: re.Pattern
    replacement: str | None = None


def _parse_candidate_entries(candidates: list[str]) -> tuple[list[str], list[_RegexCandidate]]:
    fixed: list[str] = []
    regex_items: list[_RegexCandidate] = []

    for raw_line in candidates or []:
        line = (raw_line or "").strip()
        if not line or line.startswith("#"):
            continue

        replacement: str | None = None
        expr_part = line

        if line.startswith("re:"):
            expr_part = line[3:].strip()
            if " => " in expr_part:
                expr_part, replacement = [p.strip() for p in expr_part.split(" => ", 1)]
        elif len(line) >= 2 and line.startswith("/") and line.rfind("/") > 0:
            last_slash = line.rfind("/")
            expr_part = line[1:last_slash]
            tail = line[last_slash + 1 :].strip()
            if tail.startswith("=>"):
                replacement = tail[2:].strip()

        if expr_part != line:
            try:
                compiled = re.compile(expr_part, re.IGNORECASE)
                regex_items.append(_RegexCandidate(pattern=compiled, replacement=replacement))
                continue
            except re.error:
                pass

        fixed.append(line)

    return fixed, regex_items


def _format_regex_match(item: _RegexCandidate, match_obj: re.Match) -> str:
    if item.replacement is not None:
        return match_obj.expand(item.replacement)
    return match_obj.group(0)


def correct_text_with_candidates(
    raw_text: str,
    candidates: list[str],
    roi_type: str = "text",
    min_ratio: float = CANDIDATE_MIN_RATIO,
) -> tuple[str, float, bool]:
    """
    OCR結果を候補リスト（固定文字列・正規表現）へ補正し、
    (補正後文字列, 信頼度 0-100, 低信頼度フラグ) を返す。
    """
    cleaned_candidates = [c.strip() for c in (candidates or []) if c and c.strip()]
    src = (raw_text or "").strip()

    if not cleaned_candidates:
        return src, (100.0 if src else 0.0), (not src)

    fixed_candidates, regex_items = _parse_candidate_entries(cleaned_candidates)
    fallback_fixed = fixed_candidates[0] if fixed_candidates else ""

    if not src:
        return fallback_fixed, 0.0, True

    case_insensitive = roi_type == "digits"
    src_norm = _normalize_for_candidate_match(src, case_insensitive=case_insensitive)
    if not src_norm:
        return fallback_fixed, 0.0, True

    for cand in fixed_candidates:
        cand_norm = _normalize_for_candidate_match(cand, case_insensitive=case_insensitive)
        if not cand_norm:
            continue
        if src_norm == cand_norm:
            return cand, 100.0, False

    for item in regex_items:
        m_full = item.pattern.fullmatch(src) or item.pattern.fullmatch(src_norm)
        if m_full:
            formatted = _format_regex_match(item, m_full)
            return formatted, 95.0, False

    for item in regex_items:
        m_search = item.pattern.search(src) or item.pattern.search(src_norm)
        if m_search:
            raw_matched = m_search.group(0)
            formatted = _format_regex_match(item, m_search)
            had_noise = (raw_matched != src) and (raw_matched != src_norm)
            return formatted, (80.0 if had_noise else 95.0), had_noise

    scored = []
    for cand in fixed_candidates:
        cand_norm = _normalize_for_candidate_match(cand, case_insensitive=case_insensitive)
        if not cand_norm:
            continue
        ratio = SequenceMatcher(None, src_norm, cand_norm).ratio()
        prefix_len = _prefix_match_len(src_norm, cand_norm)
        scored.append((ratio, prefix_len, cand))

    if not scored:
        return fallback_fixed, 0.0, True

    scored.sort(key=lambda entry: (entry[0], entry[1]), reverse=True)
    best_ratio, best_prefix, best_candidate = scored[0]
    tied_top = [entry for entry in scored if entry[0] == best_ratio and entry[1] == best_prefix]

    conf_pct = round(max(0.0, best_ratio) * 100.0, 2)
    is_low = (best_ratio < min_ratio) or (len(tied_top) > 1)
    return best_candidate, conf_pct, is_low