import hashlib
import os
import re
import shutil
import time
import zipfile
from pathlib import Path

import cv2
import numpy as np

from config import (
    CANDIDATE_LIST_DIR,
    COUNT_ICON_DIR,
    IMAGE_EXTS ,
    STATIC_DIR,
    TEMPLATE_ZIP_DIR,
    TEMPLATES_DIR,
    TEST_IMAGE_DIR,
    UPLOAD_DIR,
    VIDEO_EXTS,
    MEDIA_EXTS,
    THREE_DAYS_SECONDS,
)

def ensure_app_dirs() -> None:
    for d in (
        UPLOAD_DIR,
        TEST_IMAGE_DIR,
        COUNT_ICON_DIR,
        TEMPLATE_ZIP_DIR,
        CANDIDATE_LIST_DIR,
        STATIC_DIR,
        TEMPLATES_DIR,
    ):
        os.makedirs(d, exist_ok=True)


import os
import time



def safe_name_part(val: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", (val or "").strip())
    return cleaned.strip("_") or "item"


def calculate_file_hash(file_bytes: bytes) -> str:
    return hashlib.md5(file_bytes).hexdigest()


def touch_folder(folder_path: str) -> None:
    if os.path.exists(folder_path):
        now = time.time()
        os.utime(folder_path, (now, now))


def get_upload_video_folder(file_hash: str) -> str:
    return os.path.join(UPLOAD_DIR, file_hash)


def get_test_image_folder(image_hash: str) -> str:
    return os.path.join(TEST_IMAGE_DIR, image_hash)


def get_count_icon_folder(icon_hash: str) -> str:
    return os.path.join(COUNT_ICON_DIR, icon_hash)


def get_template_zip_path(zip_hash: str) -> str:
    return os.path.join(TEMPLATE_ZIP_DIR, f"{zip_hash}.zip")


def get_candidate_list_path(candidates_hash: str) -> str:
    return os.path.join(CANDIDATE_LIST_DIR, f"{candidates_hash}.txt")


def load_candidate_list_by_hash(candidates_hash: str) -> list[str]:
    """CANDIDATE_LIST_DIR/<hash>.txt を読み込み、1行1候補（前後空白除去・空行除外）のリストを返す。"""
    if not candidates_hash:
        return []
    path = get_candidate_list_path(candidates_hash)
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8-sig") as f:
        lines = [line.strip() for line in f.read().splitlines()]
    return [line for line in lines if line]


def find_video_file(video_folder: str) -> str | None:
    """ハッシュフォルダ内の動画ファイルパスを返す。存在しなければ None。"""
    if not os.path.exists(video_folder) or not os.path.isdir(video_folder):
        return None
    for fname in sorted(os.listdir(video_folder)):
        full_path = os.path.join(video_folder, fname)
        if not os.path.isfile(full_path):
            continue
        stem, ext = os.path.splitext(fname.lower())
        if stem == "video" or ext in VIDEO_EXTS:
            return full_path
    return None


def has_video_file(video_folder: str) -> bool:
    """ハッシュフォルダ中に動画ファイルが存在するかチェックする。"""
    return find_video_file(video_folder) is not None


def find_test_image_file(img_dir: str) -> str | None:
    if not os.path.exists(img_dir) or not os.path.isdir(img_dir):
        return None
    for fname in sorted(os.listdir(img_dir)):
        if fname.startswith("image."):
            return os.path.join(img_dir, fname)
    return None


def load_match_assets_by_hash(asset_hash: str, mode: str) -> dict[str, np.ndarray]:
    """
    mode == "count": COUNT_ICON_DIR/<hash>/icon.* を読み込む
    mode == "template": TEMPLATE_ZIP_DIR/<hash>.zip から画像群を読み込む
    """
    if not asset_hash:
        return {}

    if mode == "count":
        icon_dir = get_count_icon_folder(asset_hash)
        if not os.path.exists(icon_dir):
            return {}
        for fname in sorted(os.listdir(icon_dir)):
            if fname.startswith("icon."):
                img = cv2.imread(os.path.join(icon_dir, fname))
                if img is not None:
                    return {"__icon__": img}
        return {}

    if mode == "template":
        zip_path = get_template_zip_path(asset_hash)
        if not os.path.exists(zip_path):
            return {}
        templates: dict[str, np.ndarray] = {}
        with zipfile.ZipFile(zip_path, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                name = info.filename
                if "__MACOSX/" in name or Path(name).name.startswith("._"):
                    continue
                if Path(name).suffix.lower() not in IMAGE_EXTS:
                    continue
                arr = np.frombuffer(zf.read(info), dtype=np.uint8)
                img = cv2.imdecode(arr, cv2.IMREAD_UNCHANGED)
                if img is not None:
                    templates[Path(name).name] = img
        return templates

    return {}



def _iter_non_preset_target_dirs() -> list[str]:
    """presets 以外のアップロード系フォルダを返す。"""
    candidate_dirs: list[str] = []

    for fn_name in ("get_upload_video_folder", "get_test_image_folder"):
        fn = globals().get(fn_name)
        if callable(fn):
            try:
                sample = fn("__probe__")
                parent = os.path.dirname(sample)
                if parent and os.path.isdir(parent):
                    candidate_dirs.append(parent)
            except Exception:
                pass

    # フォールバックで一般的なディレクトリ名も探索
    for fallback in ("uploads", "videos", "test_images", "temp_uploads"):
        if os.path.isdir(fallback):
            candidate_dirs.append(fallback)

    # 重複除去し、presets ディレクトリは除外
    unique_dirs: list[str] = []
    seen: set[str] = set()
    for d in candidate_dirs:
        ap = os.path.abspath(d)
        if ap in seen:
            continue
        seen.add(ap)
        if os.path.basename(ap).lower() == "presets":
            continue
        unique_dirs.append(ap)

    return unique_dirs

def _get_media_target_dirs() -> list[str]:
    targets: list[str] = []
    for var_name in ("UPLOAD_DIR", "TEST_IMAGE_DIR"):
        val = globals().get(var_name)
        if isinstance(val, str) and val.strip():
            targets.append(val)

    unique_dirs: list[str] = []
    seen: set[str] = set()
    for d in targets:
        ap = os.path.abspath(d)
        if ap in seen:
            continue
        seen.add(ap)
        if os.path.basename(ap).lower() == "presets":
            continue
        if os.path.exists(ap):
            unique_dirs.append(ap)
    return unique_dirs


def cleanup_expired_folders(max_age_seconds: int = THREE_DAYS_SECONDS) -> list[str]:
    """
    presets 以外のアップロード系フォルダ配下にある、
    更新日時が max_age_seconds（既定3日）以上前の動画・画像ファイルを削除する。
    """
    removed: list[str] = []
    now = time.time()

    for base_dir in _get_media_target_dirs():
        for current_root, dirnames, filenames in os.walk(base_dir):
            dirnames[:] = [dn for dn in dirnames if dn.lower() != "presets"]
            for filename in filenames:
                ext = os.path.splitext(filename)[1].lower()
                if ext not in MEDIA_EXTS:
                    continue
                full_path = os.path.join(current_root, filename)
                try:
                    mtime = os.path.getmtime(full_path)
                except OSError:
                    continue
                if (now - mtime) >= max_age_seconds:
                    try:
                        os.remove(full_path)
                        removed.append(full_path)
                    except OSError:
                        pass

    return removed