import json
import os
import re
from fastapi import HTTPException
from models import PresetSaveRequest

PRESET_DIR = "presets"
os.makedirs(PRESET_DIR, exist_ok=True)


def sanitize_preset_filename(name: str) -> str:
    """プリセット名から安全なJSONファイル名を生成する"""
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", name.strip())
    if not cleaned:
        raise HTTPException(status_code=400, detail="プリセット名を指定してください。")
    if not cleaned.endswith(".json"):
        cleaned += ".json"
    return cleaned


def list_all_presets() -> list[dict]:
    """サーバー上のプリセットJSON一覧を返す"""
    presets = []
    for fname in sorted(os.listdir(PRESET_DIR)):
        if not fname.endswith(".json"):
            continue
        fpath = os.path.join(PRESET_DIR, fname)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                data = json.load(f)
            roi_list = data.get("rois", []) if isinstance(data, dict) else data
            preset_name = data.get("name", fname[:-5]) if isinstance(data, dict) else fname[:-5]
            aspect_ratio = data.get("aspect_ratio") if isinstance(data, dict) else None
            presets.append({
                "filename": fname,
                "name": preset_name,
                "aspect_ratio": aspect_ratio,
                "roi_count": len(roi_list) if isinstance(roi_list, list) else 0,
            })
        except Exception:
            continue
    return presets


def load_preset_by_filename(filename: str) -> dict:
    """指定されたプリセットJSONの内容を返す"""
    safe_name = sanitize_preset_filename(filename)
    fpath = os.path.join(PRESET_DIR, safe_name)
    if not os.path.exists(fpath):
        raise HTTPException(status_code=404, detail="プリセットが見つかりません。")
    with open(fpath, "r", encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict):
        return {
            "filename": safe_name,
            "name": data.get("name", safe_name[:-5]),
            "source_width": data.get("source_width"),
            "source_height": data.get("source_height"),
            "aspect_ratio": data.get("aspect_ratio"),
            "rois": data.get("rois", []),
        }
    return {
        "filename": safe_name,
        "name": safe_name[:-5],
        "source_width": None,
        "source_height": None,
        "aspect_ratio": None,
        "rois": data,
    }


def save_preset_data(req: PresetSaveRequest) -> dict:
    """現在のROI設定を割合（%）とアスペクト比付きでサーバーに保存する"""
    if req.source_width <= 0 or req.source_height <= 0:
        raise HTTPException(status_code=400, detail="有効な動画サイズが必要です。")
    safe_name = sanitize_preset_filename(req.name)
    fpath = os.path.join(PRESET_DIR, safe_name)
    payload = {
        "name": req.name.strip(),
        "source_width": req.source_width,
        "source_height": req.source_height,
        "aspect_ratio": round(req.aspect_ratio, 6),
        "rois": [r.model_dump() for r in req.rois],
    }
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=4)
    return {
        "status": "success",
        "filename": safe_name,
        "name": payload["name"],
        "aspect_ratio": payload["aspect_ratio"],
        "roi_count": len(payload["rois"]),
    }


def delete_preset_by_filename(filename: str) -> dict:
    """指定されたプリセットJSONを削除する"""
    safe_name = sanitize_preset_filename(filename)
    fpath = os.path.join(PRESET_DIR, safe_name)
    if not os.path.exists(fpath):
        raise HTTPException(status_code=404, detail="プリセットが見つかりません。")
    os.remove(fpath)
    return {"status": "success", "filename": safe_name}

def list_server_presets() -> list[dict]:
    """サーバーの presets/ フォルダ内のJSON一覧を返す"""
    presets = []
    for fname in sorted(os.listdir(PRESET_DIR)):
        if not fname.endswith(".json"):
            continue
        fpath = os.path.join(PRESET_DIR, fname)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                data = json.load(f)
            roi_list = data.get("rois", []) if isinstance(data, dict) else data
            preset_name = data.get("name", fname[:-5]) if isinstance(data, dict) else fname[:-5]
            aspect_ratio = data.get("aspect_ratio") if isinstance(data, dict) else None
            presets.append({
                "filename": fname,
                "name": preset_name,
                "aspect_ratio": aspect_ratio,
                "roi_count": len(roi_list) if isinstance(roi_list, list) else 0,
            })
        except Exception:
            continue
    return presets

def load_server_preset(filename: str) -> dict:
    """サーバー上の指定プリセットJSONを読み込んで返す"""
    safe_name = sanitize_preset_filename(filename)
    fpath = os.path.join(PRESET_DIR, safe_name)
    if not os.path.exists(fpath):
        raise HTTPException(status_code=404, detail="プリセットが見つかりません。")
    with open(fpath, "r", encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict):
        return {
            "filename": safe_name,
            "name": data.get("name", safe_name[:-5]),
            "source_width": data.get("source_width"),
            "source_height": data.get("source_height"),
            "aspect_ratio": data.get("aspect_ratio"),
            "rois": data.get("rois", []),
        }
    return {
        "filename": safe_name,
        "name": safe_name[:-5],
        "source_width": None,
        "source_height": None,
        "aspect_ratio": None,
        "rois": data if isinstance(data, list) else [],
    }