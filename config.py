from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

BG_COLOR_TOLERANCE: float = 24.0
BG_TRIM_TOLERANCE: float = 32.0
FRAME_COLOR_TOLERANCE: float = 24.0

UPLOAD_DIR = str(BASE_DIR / "uploaded_videos")
TEST_IMAGE_DIR = str(BASE_DIR / "test_images")
COUNT_ICON_DIR = str(BASE_DIR / "count_icons")
TEMPLATE_ZIP_DIR = str(BASE_DIR / "template_zips")
CANDIDATE_LIST_DIR = str(BASE_DIR / "candidate_lists")
STATIC_DIR = str(BASE_DIR / "static")
TEMPLATES_DIR = str(BASE_DIR / "templates")

TARGET_WIDTH = 1280
TARGET_HEIGHT = 720

VIDEO_SKIP_FRAMES: int = 2
VIDEO_REQUIRED_STABLE_FRAMES: int = 3
SCENE_DIFF_STABLE_THRESHOLD: float = 2.0
SCENE_CHANGE_DIFF_THRESHOLD: float = 10.0

ICON_BG_TOLERANCE: float = 28.0
ICON_MATCH_THRESHOLD: float = 0.55
ICON_MIN_CENTER_DIST_RATIO: float = 0.7
ICON_SCALES: tuple[float, ...] = (0.9, 0.95, 1.0, 1.05, 1.1)

TEMPLATE_MATCH_THRESHOLD: float = 0.75

CANDIDATE_MIN_RATIO: float = 0.6

OCR_RESIZE_SCALE: int = 3
OCR_LOW_CONFIDENCE_THRESHOLD: float = 0.8

VIDEO_EXTS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v", ".flv", ".wmv"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
MEDIA_EXTS = VIDEO_EXTS| IMAGE_EXTS
THREE_DAYS_SECONDS = 3 * 24 * 60 * 60  # 保持期間（24時間）