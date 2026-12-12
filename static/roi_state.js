const testImageFileInput = document.getElementById('testImageFile');
const videoFileInput = document.getElementById('videoFile');
const imagePreview = document.getElementById('imagePreview');
const videoPreview = document.getElementById('videoPreview');
const mediaInfo = document.getElementById('mediaInfo');
const canvas = document.getElementById('roiCanvas');
const ctx = canvas ? canvas.getContext('2d') : null;
const leftPanel = document.getElementById('leftPanel');
const rightPanel = document.getElementById('rightPanel');

const serverPresetSelect = document.getElementById('serverPresetSelect');
const loadServerPresetBtn = document.getElementById('loadServerPresetBtn');
const refreshServerPresetBtn = document.getElementById('refreshServerPresetBtn');
const presetNameInput = document.getElementById('presetNameInput');
const exportPresetBtn = document.getElementById('exportPresetBtn');
const importPresetFile = document.getElementById('importPresetFile');

const modeStatus = document.getElementById('modeStatus');
const labelInput = document.getElementById('labelInput');
const testRunBtn = document.getElementById('testRunBtn');
const uploadVideoBtn = document.getElementById('uploadVideoBtn');
const processVideoBtn = document.getElementById('processVideoBtn');
const roiTableBody = document.querySelector('#roiTable tbody');
const resultDiv = document.getElementById('result');

const countModal = document.getElementById('countModal');
const countModalTitle = document.getElementById('countModalTitle');
const startIconCropBtn = document.getElementById('startIconCropBtn');
const iconUploadInput = document.getElementById('iconUploadInput');
const iconCropStatus = document.getElementById('iconCropStatus');
const iconPreviewImg = document.getElementById('iconPreviewImg');
const cancelCountModalBtn = document.getElementById('cancelCountModalBtn');
const saveCountModalBtn = document.getElementById('saveCountModalBtn');

const tabImageBtn = document.getElementById('tabImageBtn');
const tabVideoBtn = document.getElementById('tabVideoBtn');
const imageTabPanel = document.getElementById('imageTabPanel');
const videoTabPanel = document.getElementById('videoTabPanel');

const videoControlsBar = document.getElementById('videoControlsBar');
const playPauseBtn = document.getElementById('playPauseBtn');
const seekBar = document.getElementById('seekBar');
const timeDisplay = document.getElementById('timeDisplay');

const templateModal = document.getElementById('templateModal');
const templateModalTitle = document.getElementById('templateModalTitle');
const templateZipInput = document.getElementById('templateZipInput');
const templateZipStatus = document.getElementById('templateZipStatus');
const cancelTemplateModalBtn = document.getElementById('cancelTemplateModalBtn');
const saveTemplateModalBtn = document.getElementById('saveTemplateModalBtn');

let activeMediaKind = null; // 'image' | 'video'
let selectedVideoFile = null;
let currentImageHash = null;
let currentVideoHash = null;

let rois = [];
let labelCounter = 1;
let isDrawingMode = true;
let isIconCropMode = false;
let reselectingRoiIndex = null;
let editingRoiIndex = null;
let tempIconHash = null;

let isDragging = false;
let startX = 0;
let startY = 0;
let lastX = 0;
let lastY = 0;
let isSeeking = false;
let editableResults = [];

let editingTemplateRoiIndex = null;
let tempTemplateZipHash = null;
let tempTemplateZipFilename = null;

let editingCandidateRoiIndex = null;
let tempCandidateHash = null;
let tempCandidateFilename = null;
let tempCandidateCount = 0;

// ラベルごとのスポイト状態（kind: 'bg' | 'frame'）
let colorPickState = {
    active: false,
    kind: null,
    roiIndex: null,
};

const TYPE_META = {
    text: { label: '赤(日本語)', color: '#ff3b30' },
    digits: { label: '緑(英数字)', color: '#28a745' },
    count: { label: '青(カウント)', color: '#0066cc' },
    template: { label: '紫(テンプレ)', color: '#7950f2' },
};

const roundPct = (val) => Math.round(val * 10000) / 10000;
const clamp = (val, min, max) => Math.max(min, Math.min(max, val));

function normalizeHexColor(val) {
    if (typeof val !== 'string') return null;
    const trimmed = val.trim();
    if (!trimmed) return null;
    const withHash = trimmed.startsWith('#') ? trimmed : `#${trimmed}`;
    return /^#[0-9a-fA-F]{6}$/.test(withHash) ? withHash.toLowerCase() : null;
}

function normalizeCandidateConfig(cfg, type) {
    if (type !== 'text' && type !== 'digits') return null;
    if (cfg && typeof cfg === 'object' && cfg.candidates_hash) {
        return {
            candidates_hash: String(cfg.candidates_hash),
            filename: cfg.filename ? String(cfg.filename) : null,
            candidate_count: typeof cfg.candidate_count === 'number' ? cfg.candidate_count : null,
        };
    }
    return { candidates_hash: null, filename: null, candidate_count: null };
}

function normalizeTemplateConfig(cfg, type) {
    if (type !== 'template') return null;
    return cfg && typeof cfg === 'object' && cfg.zip_hash
        ? { zip_hash: String(cfg.zip_hash) }
        : { zip_hash: null };
}

function rgbToHex(r, g, b) {
    const toHex = (n) => clamp(Math.round(n), 0, 255).toString(16).padStart(2, '0');
    return `#${toHex(r)}${toHex(g)}${toHex(b)}`;
}

function getSelectedTypeMeta() {
    for (const r of document.getElementsByName('roiType')) {
        if (r.checked && TYPE_META[r.value]) {
            return { type: r.value, ...TYPE_META[r.value] };
        }
    }
    return { type: 'text', ...TYPE_META.text };
}

function getActiveMediaElement() {
    if (activeMediaKind === 'image') return imagePreview;
    if (activeMediaKind === 'video') return videoPreview;
    return null;
}

function getMediaDimensions() {
    if (activeMediaKind === 'image' && imagePreview) {
        return { w: imagePreview.naturalWidth, h: imagePreview.naturalHeight };
    }
    if (activeMediaKind === 'video' && videoPreview) {
        return { w: videoPreview.videoWidth, h: videoPreview.videoHeight };
    }
    return { w: 0, h: 0 };
}

function getRoiPct(roi, baseW, baseH) {
    return {
        xPct: typeof roi.x_pct === 'number' ? roi.x_pct : (roi.x / baseW) * 100,
        yPct: typeof roi.y_pct === 'number' ? roi.y_pct : (roi.y / baseH) * 100,
        wPct: typeof roi.w_pct === 'number' ? roi.w_pct : (roi.w / baseW) * 100,
        hPct: typeof roi.h_pct === 'number' ? roi.h_pct : (roi.h / baseH) * 100,
    };
}

function buildNormalizedRoi(raw, baseW, baseH, fallbackLabel = '') {
    const type = TYPE_META[raw.type] ? raw.type : 'text';
    const { xPct, yPct, wPct, hPct } = getRoiPct(raw, baseW, baseH);
    const x = clamp(Math.round((xPct / 100) * baseW), 0, Math.max(0, baseW - 1));
    const y = clamp(Math.round((yPct / 100) * baseH), 0, Math.max(0, baseH - 1));
    const w = clamp(Math.round((wPct / 100) * baseW), 1, Math.max(1, baseW - x));
    const h = clamp(Math.round((hPct / 100) * baseH), 1, Math.max(1, baseH - y));

    return {
        ...raw,
        x,
        y,
        w,
        h,
        x_pct: roundPct(xPct),
        y_pct: roundPct(yPct),
        w_pct: roundPct(wPct),
        h_pct: roundPct(hPct),
        label: raw.label || fallbackLabel,
        color: raw.color || TYPE_META[type].color,
        type,
        bg_color: normalizeHexColor(raw.bg_color),
        frame_color: normalizeHexColor(raw.frame_color),
        count_config: type === 'count' ? (raw.count_config || { icon_hash: null }) : null,
        template_config: normalizeTemplateConfig(raw.template_config, type),
        candidate_config: normalizeCandidateConfig(raw.candidate_config, type),
    };
}

function recalculateRoisForActiveMedia() {
    const { w: mw, h: mh } = getMediaDimensions();
    if (!mw || !mh) return;
    rois = rois.map((roi, idx) => buildNormalizedRoi(roi, mw, mh, roi.label || `area_${idx + 1}`));
}

function applyPresetData(data, sourceLabel = '') {
    const list = Array.isArray(data) ? data : (Array.isArray(data.rois) ? data.rois : []);
    const srcW = Number(data.source_width) > 0 ? Number(data.source_width) : 1920;
    const srcH = Number(data.source_height) > 0 ? Number(data.source_height) : 1080;
    const { w: mw, h: mh } = getMediaDimensions();
    const targetW = mw > 0 ? mw : srcW;
    const targetH = mh > 0 ? mh : srcH;

    rois = list.map((r, idx) => buildNormalizedRoi(r, targetW, targetH, `area_${idx + 1}`));

    if (data.name && presetNameInput) {
        presetNameInput.value = data.name;
    }
    labelCounter = rois.length + 1;
    if (labelInput) {
        labelInput.value = `area_${labelCounter}`;
    }
    updateRoiTable();
    redrawCanvas();

    let aspectNote = '';
    const savedAspect = Number(data.aspect_ratio) > 0 ? Number(data.aspect_ratio) : (srcW / srcH);
    if (mw > 0 && mh > 0 && savedAspect > 0) {
        const currentAspect = mw / mh;
        const diffPct = (Math.abs(currentAspect - savedAspect) / savedAspect) * 100;
        if (diffPct > 1.0) {
            aspectNote = `\n※保存時アスペクト比 (${savedAspect.toFixed(4)}) と現在のメディア (${currentAspect.toFixed(4)}) に約${diffPct.toFixed(1)}%の差があります。現在のサイズ (${mw}x${mh}) に合わせて再計算しました。`;
        }
    }
    if (resultDiv) {
        resultDiv.textContent = `${sourceLabel} を読み込みました（${rois.length}件）。${aspectNote}`;
    }
    syncCanvasSize();
}

async function fetchServerPresetList() {
    if (!serverPresetSelect) return;
    try {
        const res = await fetch('/presets');
        const data = await res.json();
        serverPresetSelect.innerHTML = '<option value="">-- サーバーのプリセットを選択 --</option>';
        (data.presets || []).forEach((p) => {
            const opt = document.createElement('option');
            opt.value = p.filename;
            const ar = p.aspect_ratio ? ` / AR:${Number(p.aspect_ratio).toFixed(3)}` : '';
            opt.textContent = `${p.name} (${p.roi_count}件${ar}) [${p.filename}]`;
            serverPresetSelect.appendChild(opt);
        });
    } catch (err) {
        if (resultDiv) resultDiv.textContent = `サーバープリセット一覧取得エラー: ${err}`;
    }
}

loadServerPresetBtn?.addEventListener('click', async () => {
    const filename = serverPresetSelect?.value || '';
    if (!filename) {
        alert('サーバーのプリセットを選択してください。');
        return;
    }
    try {
        const res = await fetch(`/presets/${encodeURIComponent(filename)}`);
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'プリセットの取得に失敗しました');
        applyPresetData(data, `サーバープリセット「${data.name || filename}」`);
    } catch (err) {
        if (resultDiv) resultDiv.textContent = `サーバープリセット読込エラー: ${err}`;
    }
});

refreshServerPresetBtn?.addEventListener('click', fetchServerPresetList);
fetchServerPresetList();

exportPresetBtn?.addEventListener('click', () => {
    if (rois.length === 0) {
        alert('出力するROI矩形がありません。');
        return;
    }
    const { w: mw, h: mh } = getMediaDimensions();
    const baseW = mw || 1920;
    const baseH = mh || 1080;
    const presetName = presetNameInput?.value.trim() || 'roi_preset';

    const presetPayload = {
        name: presetName,
        source_width: baseW,
        source_height: baseH,
        aspect_ratio: Math.round((baseW / baseH) * 1000000) / 1000000,
        rois: rois.map((r) => {
            const { xPct, yPct, wPct, hPct } = getRoiPct(r, baseW, baseH);
            return {
                label: r.label,
                type: r.type,
                color: r.color,
                x_pct: roundPct(xPct),
                y_pct: roundPct(yPct),
                w_pct: roundPct(wPct),
                h_pct: roundPct(hPct),
                bg_color: normalizeHexColor(r.bg_color),
                frame_color: normalizeHexColor(r.frame_color),
                count_config: r.type === 'count' ? (r.count_config || { icon_hash: null }) : null,
                template_config: normalizeTemplateConfig(r.template_config, r.type),
                candidate_config: normalizeCandidateConfig(r.candidate_config, r.type),
            };
        }),
    };

    const jsonText = JSON.stringify(presetPayload, null, 2);
    const blob = new Blob([jsonText], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    const safeFilename = `${presetName.replace(/[\\/:*?"<>|]+/g, '_')}.json`;
    a.href = url;
    a.download = safeFilename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);

    if (resultDiv) {
        resultDiv.textContent = `プリセットJSON「${safeFilename}」を出力しました。\n\n${jsonText}`;
    }
});

importPresetFile?.addEventListener('change', async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    try {
        const data = JSON.parse(await file.text());
        applyPresetData(data, `ローカルJSON「${file.name}」`);
    } catch (err) {
        if (resultDiv) resultDiv.textContent = `JSON読込エラー: ${err}`;
    } finally {
        importPresetFile.value = '';
    }
});

function drawRect(x, y, w, h, color, style = 'solid') {
    if (!ctx) return;
    ctx.beginPath();
    ctx.strokeStyle = color;
    ctx.lineWidth = 3;
    ctx.setLineDash(style === 'dash' ? [6, 6] : []);
    ctx.strokeRect(x, y, w, h);
}

function redrawCanvas() {
    if (!ctx || !canvas) return;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    rois.forEach((roi, idx) => {
        drawRect(roi.x, roi.y, roi.w, roi.h, roi.color, 'solid');
        ctx.fillStyle = roi.color;
        ctx.font = '16px sans-serif';
        ctx.fillText(`${roi.label} (#${idx + 1})`, roi.x + 4, roi.y > 20 ? roi.y - 5 : roi.y + 18);
    });
}

function syncCanvasSize() {
    const el = getActiveMediaElement();
    const { w, h } = getMediaDimensions();
    if (!canvas || !el || !w || !h) return;
    canvas.width = w;
    canvas.height = h;
    canvas.style.width = `${el.clientWidth}px`;
    canvas.style.height = `${el.clientHeight}px`;
    redrawCanvas();
}

window.addEventListener('resize', syncCanvasSize);

const typePanel = document.getElementById('typePanel');
const toggleTypePanelBtn = document.getElementById('toggleTypePanelBtn');

let isTypePanelOpen = true;
let autoHiddenTypePanel = false;

function syncTypePanelUi() {
    const visible = isTypePanelOpen && !autoHiddenTypePanel;
    if (typePanel) typePanel.style.display = visible ? 'flex' : 'none';
    if (toggleTypePanelBtn) toggleTypePanelBtn.textContent = visible ? '折りたたむ' : '表示する';
}

function setTypePanelOpen(open) {
    isTypePanelOpen = Boolean(open);
    autoHiddenTypePanel = false;
    syncTypePanelUi();
}

function setAutoHideTypePanel(hide) {
    autoHiddenTypePanel = Boolean(hide);
    syncTypePanelUi();
}

toggleTypePanelBtn?.addEventListener('click', () => setTypePanelOpen(!isTypePanelOpen));

const rightPanelToggleBtn = document.getElementById('rightPanelToggleBtn');

let isRightPanelOpen = false;
let autoHiddenRightPanel = false;

function syncRightPanelDrawer() {
    const shouldShow = isRightPanelOpen && !autoHiddenRightPanel;
    if (rightPanel) {
        rightPanel.style.display = '';
        rightPanel.classList.toggle('drawer-open', shouldShow);
    }
    if (rightPanelToggleBtn) {
        rightPanelToggleBtn.setAttribute('aria-expanded', shouldShow ? 'true' : 'false');
        rightPanelToggleBtn.textContent = shouldShow ? '✕ 閉じる' : '☰ パネル';
    }
}

function setRightPanelOpen(open) {
    isRightPanelOpen = Boolean(open);
    autoHiddenRightPanel = false;
    syncRightPanelDrawer();
}

function setAutoHideRightPanel(hide) {
    autoHiddenRightPanel = Boolean(hide);
    syncRightPanelDrawer();
}

rightPanelToggleBtn?.addEventListener('click', () => setRightPanelOpen(!isRightPanelOpen));