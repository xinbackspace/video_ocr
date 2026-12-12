import json
import os
import subprocess
import tempfile

import cv2
import numpy as np
from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from config import TARGET_WIDTH
from dir import (
    calculate_file_hash,
    cleanup_expired_folders,
    get_candidate_list_path,
    get_count_icon_folder,
    get_template_zip_path,
    get_test_image_folder,
    get_upload_video_folder,
    has_video_file,
    load_candidate_list_by_hash,
    load_match_assets_by_hash,
    touch_folder,
)

router = APIRouter()


def calc_aspect_resized_size(orig_w: int, orig_h: int, max_width: int = TARGET_WIDTH) -> tuple[int, int]:
    """横幅上限 max_width を守りつつアスペクト比を維持した偶数サイズを返す。"""
    if orig_w <= 0 or orig_h <= 0:
        return max_width, 720
    target_w = min(orig_w, max_width)
    raw_h = orig_h * (target_w / orig_w)
    target_h = max(2, int(round(raw_h / 2.0)) * 2)
    return target_w, target_h


def save_resized_image_keep_aspect(src_bytes: bytes, dest_path: str, max_width: int = TARGET_WIDTH) -> None:
    """テスト画像を横幅上限 max_width・アスペクト比維持で保存する（max_width以下は等倍）。"""
    arr = np.frombuffer(src_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("画像をデコードできませんでした。")

    orig_h, orig_w = img.shape[:2]
    target_w = min(orig_w, max_width)
    target_h = max(1, int(round(orig_h * (target_w / orig_w))))

    if (target_w, target_h) != (orig_w, orig_h):
        interp = cv2.INTER_AREA if target_w < orig_w else cv2.INTER_CUBIC
        img = cv2.resize(img, (target_w, target_h), interpolation=interp)

    ext = os.path.splitext(dest_path)[1] or ".png"
    ok, encoded = cv2.imencode(ext, img)
    if not ok:
        raise ValueError("画像のエンコードに失敗しました。")
    with open(dest_path, "wb") as f:
        f.write(encoded.tobytes())


def resize_video_keep_aspect(input_path: str, output_path: str, max_width: int = TARGET_WIDTH) -> None:
    """
    動画ファイルを横幅上限 max_width・アスペクト比維持で output_path に保存する。
    元幅が max_width 以下の場合は拡大しない。
    """
    tmp_out = f"{output_path}.tmp{os.path.splitext(output_path)[1] or '.mp4'}"

    try:
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            input_path,
            "-vf",
            f"scale='min({max_width},iw)':-2",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "20",
            "-c:a",
            "copy",
            tmp_out,
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.replace(tmp_out, output_path)
        return
    except Exception:
        if os.path.exists(tmp_out):
            os.remove(tmp_out)

    cap = cv2.VideoCapture(input_path)
    if not cap.isOpened():
        raise RuntimeError("動画を開けませんでした。")

    orig_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    orig_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = cap.get(cv2.CAP_PROP_FPS)
    if fps <= 0:
        fps = 30.0

    target_w, target_h = calc_aspect_resized_size(orig_w, orig_h, max_width=max_width)
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(tmp_out, fourcc, fps, (target_w, target_h))
    if not writer.isOpened():
        cap.release()
        raise RuntimeError("リサイズ動画の書き込みを開始できませんでした。")

    while True:
        ret, frame = cap.read()
        if not ret:
            break
        if (frame.shape[1], frame.shape[0]) != (target_w, target_h):
            interp = cv2.INTER_AREA if target_w < frame.shape[1] else cv2.INTER_CUBIC
            frame = cv2.resize(frame, (target_w, target_h), interpolation=interp)
        writer.write(frame)

    cap.release()
    writer.release()
    os.replace(tmp_out, output_path)


@router.post("/upload-icon/")
async def upload_icon(file: UploadFile = File(...)):
    """カウント用アイコンはそのまま保存（リサイズ・保持期限削除の対象外）。"""
    contents = await file.read()
    if not contents:
        raise HTTPException(status_code=400, detail="アイコン画像が空です。")
    icon_hash = calculate_file_hash(contents)
    icon_dir = get_count_icon_folder(icon_hash)
    os.makedirs(icon_dir, exist_ok=True)
    ext = os.path.splitext(file.filename or "icon.png")[1].lower() or ".png"
    save_path = os.path.join(icon_dir, f"icon{ext}")
    if not os.path.exists(save_path):
        with open(save_path, "wb") as f:
            f.write(contents)
    return {"status": "success", "icon_hash": icon_hash, "filename": f"icon{ext}"}


@router.post("/upload-candidate-list/")
async def upload_candidate_list(file: UploadFile = File(...)):
    """候補リスト（.txt: 1行1候補）を保存する（保持期限削除の対象外）。"""
    contents = await file.read()
    if not contents:
        raise HTTPException(status_code=400, detail="候補リストファイルが空です。")

    candidates_hash = calculate_file_hash(contents)
    save_path = get_candidate_list_path(candidates_hash)
    os.makedirs(os.path.dirname(save_path), exist_ok=True)

    if not os.path.exists(save_path):
        with open(save_path, "wb") as f:
            f.write(contents)

    candidates = load_candidate_list_by_hash(candidates_hash)
    if not candidates:
        if os.path.exists(save_path):
            os.remove(save_path)
        raise HTTPException(status_code=400, detail="有効な候補行が1件も見つかりません。")

    return {
        "status": "success",
        "candidates_hash": candidates_hash,
        "filename": file.filename or f"{candidates_hash}.txt",
        "candidate_count": len(candidates),
    }


@router.post("/upload-template-zip/")
async def upload_template_zip(file: UploadFile = File(...)):
    """テンプレート画像群のZIPを保存する（保持期限削除の対象外）。"""
    contents = await file.read()
    if not contents:
        raise HTTPException(status_code=400, detail="ZIPファイルが空です。")

    zip_hash = calculate_file_hash(contents)
    save_path = get_template_zip_path(zip_hash)
    os.makedirs(os.path.dirname(save_path), exist_ok=True)

    if not os.path.exists(save_path):
        with open(save_path, "wb") as f:
            f.write(contents)

    try:
        templates = load_match_assets_by_hash(zip_hash, mode="template")
    except Exception as e:
        if os.path.exists(save_path):
            os.remove(save_path)
        raise HTTPException(status_code=400, detail=f"ZIPファイルの読み込みに失敗しました: {str(e)}")

    if not templates:
        if os.path.exists(save_path):
            os.remove(save_path)
        raise HTTPException(status_code=400, detail="ZIP内に有効なテンプレート画像が見つかりません。")

    return {
        "status": "success",
        "zip_hash": zip_hash,
        "filename": file.filename or f"{zip_hash}.zip",
        "template_count": len(templates),
    }


@router.post("/test-image/")
async def upload_test_image(file: UploadFile = File(...)):
    cleanup_expired_folders()
    contents = await file.read()
    if not contents:
        raise HTTPException(status_code=400, detail="テスト画像が空です。")
    img_hash = calculate_file_hash(contents)
    img_dir = get_test_image_folder(img_hash)
    os.makedirs(img_dir, exist_ok=True)
    ext = os.path.splitext(file.filename or "test.png")[1].lower() or ".png"
    save_path = os.path.join(img_dir, f"image{ext}")
    try:
        save_resized_image_keep_aspect(contents, save_path)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    touch_folder(img_dir)
    return {"status": "success", "image_hash": img_hash, "filename": f"image{ext}"}


@router.post("/upload/")
async def upload_video(
    file: UploadFile = File(...),
    rois: str = Form(default="[]"),
):
    cleanup_expired_folders()
    try:
        contents = await file.read()
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"ファイルの読み込みに失敗しました: {str(e)}")

    file_hash = calculate_file_hash(contents)
    video_folder = get_upload_video_folder(file_hash)
    original_ext = os.path.splitext(file.filename or "video.mp4")[1].lower() or ".mp4"
    save_filename = f"video{original_ext}"
    save_path = os.path.join(video_folder, save_filename)
    roi_json_path = os.path.join(video_folder, "roi.json")

    try:
        roi_data = json.loads(rois)
    except json.JSONDecodeError:
        roi_data = []

    os.makedirs(video_folder, exist_ok=True)
    with open(roi_json_path, "w", encoding="utf-8") as f:
        json.dump(roi_data, f, ensure_ascii=False, indent=4)

    with tempfile.NamedTemporaryFile(delete=False, suffix=original_ext) as tmp_f:
        tmp_f.write(contents)
        tmp_raw_path = tmp_f.name

    try:
        resize_video_keep_aspect(tmp_raw_path, save_path)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"動画のリサイズ保存に失敗しました: {str(e)}")
    finally:
        if os.path.exists(tmp_raw_path):
            os.remove(tmp_raw_path)

    touch_folder(video_folder)
    return {
        "status": "success",
        "hash": file_hash,
        "filename": save_filename,
        "has_video": has_video_file(video_folder),
        "roi_count": len(roi_data),
    }


@router.get("/upload/{file_hash}/video-exists")
async def check_video_exists(file_hash: str):
    cleanup_expired_folders()
    video_folder = get_upload_video_folder(file_hash)
    return {"hash": file_hash, "has_video": has_video_file(video_folder)}