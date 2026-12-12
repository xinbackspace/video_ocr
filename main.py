import json
import os

import cv2
import numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import asyncio
from contextlib import asynccontextmanager

from config import (
    SCENE_CHANGE_DIFF_THRESHOLD,
    SCENE_DIFF_STABLE_THRESHOLD,
    STATIC_DIR,
    TEMPLATE_MATCH_THRESHOLD,
    TEMPLATES_DIR,
    VIDEO_REQUIRED_STABLE_FRAMES,
    VIDEO_SKIP_FRAMES,
)
from dir import (
    cleanup_expired_folders,
    ensure_app_dirs,
    find_test_image_file,
    find_video_file,
    get_test_image_folder,
    get_upload_video_folder,
    load_candidate_list_by_hash,
    load_match_assets_by_hash,
    safe_name_part,
    touch_folder,
)
from models import TestImageRunRequest
from ocr_engine import (
    correct_text_with_candidates,
    count_by_icon_template,
    match_by_zip_templates,
    perform_ocr_with_confidence,
    prepare_roi_for_recognition,
)
from preset_manager import list_server_presets, load_server_preset
from upload_router import router as upload_router

ensure_app_dirs()

app = FastAPI(title="OCR Video Processor")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.include_router(upload_router)

async def _periodic_cleanup_loop(interval_seconds: int = 3600):
    while True:
        try:
            removed = await asyncio.to_thread(cleanup_expired_folders)
            if removed:
                print(f"[CLEANUP] 3日経過した動画/画像を {len(removed)} 件削除しました。")
        except Exception as e:
            print(f"[CLEANUP ERROR] {e}")
        await asyncio.sleep(interval_seconds)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await asyncio.to_thread(cleanup_expired_folders)
    task = asyncio.create_task(_periodic_cleanup_loop(3600))
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

class SaveEditedResultRequest(BaseModel):
    results: list[dict]


# =====================================================================
# ROI評価・共有HTMLヘルパー
# =====================================================================

def resolve_roi_rect(roi: dict, fw: int, fh: int) -> tuple[int, int, int, int]:
    if all(k in roi and isinstance(roi[k], (int, float)) for k in ("x_pct", "y_pct", "w_pct", "h_pct")):
        x = int(round((float(roi["x_pct"]) / 100.0) * fw))
        y = int(round((float(roi["y_pct"]) / 100.0) * fh))
        w = int(round((float(roi["w_pct"]) / 100.0) * fw))
        h = int(round((float(roi["h_pct"]) / 100.0) * fh))
    else:
        x = int(roi.get("x", 0))
        y = int(roi.get("y", 0))
        w = int(roi.get("w", 0))
        h = int(roi.get("h", 0))

    x1 = max(0, min(fw, x))
    y1 = max(0, min(fh, y))
    x2 = max(0, min(fw, x + w))
    y2 = max(0, min(fh, y + h))
    return x1, y1, x2, y2


def match_icon_or_templates(
    trimmed_crop: np.ndarray,
    mode: str,
    icon_img=None,
    templates: dict[str, np.ndarray] | None = None,
    fg_mask=None,
    threshold: float = TEMPLATE_MATCH_THRESHOLD,
):
    if mode == "count":
        val = count_by_icon_template(trimmed_crop, icon_img, fg_mask=fg_mask)
        return val, (100.0 if val > 0 else 0.0), False

    if mode == "template":
        matched_name, conf_pct = match_by_zip_templates(
            trimmed_crop,
            templates or {},
            threshold=threshold,
        )
        return matched_name, conf_pct, (matched_name is None)

    return None, 0.0, True


def evaluate_roi_on_frame(frame, roi: dict):
    fh, fw, _ = frame.shape
    x1, y1, x2, y2 = resolve_roi_rect(roi, fw, fh)
    if x2 <= x1 or y2 <= y1:
        return None, {"value": "", "confidence": 0.0, "low_confidence": True}

    raw_crop = frame[y1:y2, x1:x2]
    roi_type = roi.get("type", "text")
    bg_color = roi.get("bg_color") or None

    trimmed_crop, clean_bgr, fg_mask = prepare_roi_for_recognition(raw_crop, bg_color_hex=bg_color)

    if roi_type in ("count", "template"):
        if roi_type == "count":
            cfg = roi.get("count_config") or {}
            icon_img = load_match_assets_by_hash(cfg.get("icon_hash") or "", mode="count").get("__icon__")
            templates = None
        else:
            cfg = roi.get("template_config") or {}
            icon_img = None
            templates = load_match_assets_by_hash(cfg.get("zip_hash") or "", mode="template")

        val, conf, is_low = match_icon_or_templates(
            trimmed_crop,
            mode=roi_type,
            icon_img=icon_img,
            templates=templates,
            fg_mask=fg_mask,
        )
        return trimmed_crop, {
            "value": val,
            "confidence": conf,
            "low_confidence": is_low,
        }

    text, conf, is_low = perform_ocr_with_confidence(clean_bgr, roi_type)
    cand_cfg = roi.get("candidate_config") or {}
    cand_hash = cand_cfg.get("candidates_hash") or ""
    if cand_hash:
        candidates = load_candidate_list_by_hash(cand_hash)
        if candidates:
            text, conf, is_low = correct_text_with_candidates(
                text,
                candidates,
                roi_type=roi_type,
            )

    return clean_bgr, {
        "value": text,
        "confidence": conf,
        "low_confidence": is_low,
    }


_SHARE_EXCLUDED_KEYS = {"timestamp_sec", "frame_idx"}


def _sanitize_share_results(results: list[dict]) -> list[dict]:
    cleaned: list[dict] = []
    for item in results or []:
        if not isinstance(item, dict):
            continue
        base = item.get("data") if isinstance(item.get("data"), dict) else item
        row = {k: v for k, v in base.items() if k not in _SHARE_EXCLUDED_KEYS}
        cleaned.append(row)
    return cleaned


def render_share_html(file_hash: str, results: list[dict]) -> str:
    tpl_path = os.path.join(TEMPLATES_DIR, "share_result.html")
    if os.path.exists(tpl_path):
        with open(tpl_path, "r", encoding="utf-8") as f:
            tpl = f.read()
    else:
        tpl = """<!doctype html>
<html lang="ja">
<head>
  <meta charset="utf-8">
  <title>解析結果 - __FILE_HASH__</title>
</head>
<body>
  <h2>解析結果（ID: __FILE_HASH__）</h2>
  <div id="count"></div>
  <div id="list"></div>
  <script id="resultData" type="application/json">__RESULT_JSON__</script>
</body>
</html>"""

    sanitized = _sanitize_share_results(results)
    safe_json = (
        json.dumps(sanitized, ensure_ascii=False)
        .replace("</", "<\\/")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    return tpl.replace("__FILE_HASH__", file_hash).replace("__RESULT_JSON__", safe_json)


# =====================================================================
# エンドポイント（画面・プリセット・解析・結果共有）
# =====================================================================

@app.get("/", response_class=HTMLResponse)
async def index():
    html_path = os.path.join(TEMPLATES_DIR, "index.html")
    if not os.path.exists(html_path):
        raise HTTPException(status_code=404, detail="index.htmlが見つかりません")
    with open(html_path, "r", encoding="utf-8") as f:
        return f.read()


@app.get("/presets")
async def get_presets():
    return {"presets": list_server_presets()}


@app.get("/presets/{filename}")
async def get_preset_detail(filename: str):
    return load_server_preset(filename)


@app.post("/test-image/run")
async def run_test_image(req: TestImageRunRequest):
    img_dir = get_test_image_folder(req.image_hash)
    if not os.path.exists(img_dir):
        raise HTTPException(status_code=404, detail="テスト画像フォルダが見つかりません。")
    img_path = find_test_image_file(img_dir)
    if not img_path:
        raise HTTPException(status_code=404, detail="テスト画像が見つかりません。")

    frame = cv2.imread(img_path)
    if frame is None:
        raise HTTPException(status_code=500, detail="テスト画像を読み込めませんでした。")

    touch_folder(img_dir)
    rois_data = [r.model_dump() for r in req.rois]
    with open(os.path.join(img_dir, "roi.json"), "w", encoding="utf-8") as f:
        json.dump(rois_data, f, ensure_ascii=False, indent=4)

    output = {}
    for idx, roi in enumerate(rois_data):
        label = (roi.get("label") or "").strip() or f"roi_{idx + 1}"
        _, val = evaluate_roi_on_frame(frame, roi)
        output[label] = val

    with open(os.path.join(img_dir, "test_result.json"), "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=4)

    return {"status": "success", "image_hash": req.image_hash, "results": output}


@app.post("/process/{file_hash}")
async def process_video(file_hash: str):
    video_folder = get_upload_video_folder(file_hash)
    if not os.path.exists(video_folder):
        raise HTTPException(status_code=404, detail="指定されたハッシュのフォルダが見つかりません。")

    video_path = find_video_file(video_folder)
    if not video_path:
        raise HTTPException(status_code=404, detail="ハッシュフォルダ内に動画ファイルが見つかりません。")

    touch_folder(video_folder)
    roi_json_path = os.path.join(video_folder, "roi.json")
    if not os.path.exists(roi_json_path):
        raise HTTPException(status_code=400, detail="roi.jsonが見つかりません。")

    with open(roi_json_path, "r", encoding="utf-8") as f:
        rois = json.load(f)

    valid_rois = [r for r in rois if r.get("type", "text") in ["text", "digits", "count", "template"]]
    if not valid_rois:
        raise HTTPException(status_code=400, detail="対象の矩形が登録されていません。")

    debug_crop_dir = os.path.join(video_folder, "debug_crops")
    os.makedirs(debug_crop_dir, exist_ok=True)

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise HTTPException(status_code=500, detail="動画ファイルを開けませんでした。")

    fps = cap.get(cv2.CAP_PROP_FPS)
    if fps <= 0:
        fps = 30.0

    results = []
    prev_grays = {}
    stable_count = 0
    is_already_recorded_for_this_scene = False
    frame_idx = 0
    skip_frames = VIDEO_SKIP_FRAMES
    required_stable_frames = VIDEO_REQUIRED_STABLE_FRAMES

    while cap.isOpened():
        ret, frame = cap.read()
        if not ret:
            break

        if frame_idx % skip_frames == 0:
            current_time_sec = round(frame_idx / fps, 2)
            fh, fw, _ = frame.shape
            current_grays = {}
            all_stable = True
            has_previous = len(prev_grays) > 0
            max_scene_diff = 0.0

            for idx, roi in enumerate(valid_rois):
                label = (roi.get("label") or "").strip() or f"roi_{idx + 1}"
                x1, y1, x2, y2 = resolve_roi_rect(roi, fw, fh)
                if x2 <= x1 or y2 <= y1:
                    continue

                crop = frame[y1:y2, x1:x2]
                gray_crop = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
                current_grays[label] = {"crop": crop, "gray": gray_crop, "roi": roi}

                if has_previous and label in prev_grays:
                    diff = cv2.absdiff(gray_crop, prev_grays[label]["gray"])
                    mean_diff = float(cv2.mean(diff)[0])
                    if mean_diff > max_scene_diff:
                        max_scene_diff = mean_diff
                    if mean_diff > SCENE_DIFF_STABLE_THRESHOLD:
                        all_stable = False

            if has_previous:
                if max_scene_diff > SCENE_CHANGE_DIFF_THRESHOLD:
                    is_already_recorded_for_this_scene = False
                if all_stable:
                    stable_count += 1
                else:
                    stable_count = 0

            if has_previous and stable_count >= required_stable_frames and not is_already_recorded_for_this_scene:
                data_set = {}
                details_set = {}
                is_any_found = False

                for idx, (label, data) in enumerate(current_grays.items()):
                    roi_type = safe_name_part(data["roi"].get("type", "roi"))
                    safe_label = safe_name_part(label)
                    name_tag = f"{roi_type}_{safe_label}" if safe_label != "item" else f"{roi_type}_{idx + 1}"
                    prefix = f"f{frame_idx}_t{current_time_sec}s_{name_tag}"

                    raw_img_name = f"{prefix}_raw.png"
                    cv2.imwrite(os.path.join(debug_crop_dir, raw_img_name), data["crop"])

                    processed_img, eval_info = evaluate_roi_on_frame(frame, data["roi"])
                    bg_img_name = None
                    if processed_img is not None and getattr(processed_img, "size", 0) > 0:
                        bg_img_name = f"{prefix}_bg.png"
                        cv2.imwrite(os.path.join(debug_crop_dir, bg_img_name), processed_img)

                    eval_info["crop_file"] = raw_img_name
                    eval_info["processed_file"] = bg_img_name

                    val = eval_info["value"]
                    data_set[label] = val
                    details_set[label] = eval_info
                    if val is not None and val != "" and val != 0:
                        is_any_found = True

                if is_any_found:
                    results.append({
                        "frame_idx": frame_idx,
                        "timestamp_sec": current_time_sec,
                        "data": data_set,
                        "details": details_set,
                    })
                    is_already_recorded_for_this_scene = True

                stable_count = 0

            prev_grays = current_grays

        frame_idx += 1

    cap.release()

    result_json_path = os.path.join(video_folder, "result.json")
    with open(result_json_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=4)

    return {
        "status": "success",
        "message": "解析が完了しました。",
        "hash": file_hash,
        "debug_folder": debug_crop_dir,
        "result_count": len(results),
        "results": results,
    }


@app.post("/process/{file_hash}/save-edited")
async def save_edited_result(file_hash: str, req: SaveEditedResultRequest):
    video_folder = get_upload_video_folder(file_hash)
    if not os.path.exists(video_folder):
        raise HTTPException(status_code=404, detail="指定されたハッシュのフォルダが見つかりません。")

    touch_folder(video_folder)
    result_json_path = os.path.join(video_folder, "result.json")
    with open(result_json_path, "w", encoding="utf-8") as f:
        json.dump(req.results, f, ensure_ascii=False, indent=4)

    share_html_path = os.path.join(video_folder, "result.html")
    with open(share_html_path, "w", encoding="utf-8") as f:
        f.write(render_share_html(file_hash, req.results))

    return {
        "status": "success",
        "hash": file_hash,
        "share_url": f"/share/{file_hash}",
        "html_path": share_html_path,
    }


@app.get("/share/{file_hash}", response_class=HTMLResponse)
async def get_shared_result(file_hash: str):
    video_folder = get_upload_video_folder(file_hash)
    result_json_path = os.path.join(video_folder, "result.json")
    if not os.path.exists(result_json_path):
        raise HTTPException(status_code=404, detail="解析結果が見つかりません。")

    with open(result_json_path, "r", encoding="utf-8") as f:
        results = json.load(f)

    return render_share_html(file_hash, results)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)