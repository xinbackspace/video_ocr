const candidateModal = document.getElementById('candidateModal');
const candidateModalTitle = document.getElementById('candidateModalTitle');
const candidateTxtInput = document.getElementById('candidateTxtInput');
const candidateTxtStatus = document.getElementById('candidateTxtStatus');
const cancelCandidateModalBtn = document.getElementById('cancelCandidateModalBtn');
const saveCandidateModalBtn = document.getElementById('saveCandidateModalBtn');

// 共通：ファイルアップロード処理
async function uploadFile(url, file, fallbackMsg) {
    const fd = new FormData();
    fd.append('file', file);
    const res = await fetch(url, { method: 'POST', body: fd });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || fallbackMsg);
    return data;
}

// 共通：モード切り替えのリセット
function resetModes(keep = null) {
    if (keep !== 'iconCrop') isIconCropMode = false;
    if (keep !== 'colorPick') colorPickState = { active: false, kind: null, roiIndex: null };
    if (keep !== 'reselect') reselectingRoiIndex = null;
}

function startColorPickForRoi(roiIndex, kind) {
    const dim = getMediaDimensions();
    if (!dim.w || !dim.h || !rois[roiIndex]) {
        alert('先に画像または動画を読み込んでください。');
        return;
    }
    resetModes('colorPick');
    colorPickState = { active: true, kind, roiIndex };
    updateModeUi();
}

function startReselectRoi(index) {
    if (!rois[index]) return;
    resetModes('reselect');
    reselectingRoiIndex = index;
    updateModeUi();
}

function createColorCell(index, kind) {
    const td = document.createElement('td');
    td.style.whiteSpace = 'nowrap';

    const isFrame = kind === 'frame';
    const propKey = isFrame ? 'frame_color' : 'bg_color';
    const currentHex = normalizeHexColor(rois[index][propKey]);

    const colorInput = document.createElement('input');
    colorInput.type = 'color';
    colorInput.value = currentHex || (isFrame ? '#0066cc' : '#ffffff');
    colorInput.title = currentHex
        ? `${isFrame ? 'フレーム色' : '背景色'}: ${currentHex}`
        : (isFrame ? '現在: 未指定' : '現在: 自動（四隅参照）');
    colorInput.style.cssText = 'width:26px; height:22px; padding:0; border:1px solid #bbb; vertical-align:middle; cursor:pointer;';

    const resetBtn = document.createElement('button');
    resetBtn.type = 'button';
    resetBtn.style.cssText = 'margin-left:4px; padding:2px 6px; font-size:11px; cursor:pointer; color:#333; background:#f1f3f5; border:1px solid #ccc;';

    const syncResetBtn = (hasColor) => {
        resetBtn.disabled = !hasColor;
        if (isFrame) {
            resetBtn.textContent = hasColor ? '解除' : 'なし';
            resetBtn.title = hasColor ? 'フレーム色指定を解除' : 'フレーム色未指定';
        } else {
            resetBtn.textContent = hasColor ? '自動へ' : '四隅';
            resetBtn.title = hasColor ? '背景色指定を解除して四隅自動に戻す' : '四隅のピクセルから自動取得中';
        }
    };
    syncResetBtn(Boolean(currentHex));

    resetBtn.addEventListener('click', () => {
        rois[index][propKey] = null;
        updateRoiTable();
    });
    colorInput.addEventListener('focus', () => setAutoHideRightPanel(true));
    colorInput.addEventListener('blur', () => setAutoHideRightPanel(false));
    colorInput.addEventListener('input', () => {
        rois[index][propKey] = colorInput.value.toLowerCase();
        syncResetBtn(true);
    });
    colorInput.addEventListener('change', () => {
        rois[index][propKey] = colorInput.value.toLowerCase();
        updateRoiTable();
    });

    td.append(colorInput, resetBtn);
    return td;
}

function updateRoiTable() {
    if (!roiTableBody) return;
    roiTableBody.innerHTML = '';

    rois.forEach((roi, index) => {
        const meta = TYPE_META[roi.type] || TYPE_META.text;
        const tr = document.createElement('tr');

        const tdLabel = document.createElement('td');
        const labelEdit = document.createElement('input');
        labelEdit.type = 'text';
        labelEdit.className = 'label-edit';
        labelEdit.value = roi.label;
        labelEdit.addEventListener('change', (e) => {
            const val = e.target.value.trim();
            if (!val) {
                e.target.value = rois[index].label;
                return;
            }
            rois[index].label = val;
            redrawCanvas();
        });
        tdLabel.appendChild(labelEdit);

        const tdType = document.createElement('td');
        const badge = document.createElement('span');
        badge.style.cssText = `color:${meta.color}; font-weight:bold; font-size:12px;`;
        badge.textContent = meta.label;
        tdType.appendChild(badge);

        if (roi.type === 'text' || roi.type === 'digits') {
            const candBtn = document.createElement('button');
            candBtn.type = 'button';
            const hasCand = Boolean(roi.candidate_config?.candidates_hash);
            candBtn.textContent = hasCand ? '候補✓' : '候補';
            candBtn.style.cssText = hasCand
                ? 'background:#198754; color:#fff; padding:3px 7px; font-size:11px; margin-left:4px;'
                : 'background:#6c757d; color:#fff; padding:3px 7px; font-size:11px; margin-left:4px;';
            candBtn.title = hasCand
                ? `候補リスト設定済み (hash: ${roi.candidate_config.candidates_hash})`
                : '候補リスト(.txt)を設定';
            candBtn.addEventListener('click', () => openCandidateModal(index));
            tdType.appendChild(candBtn);
        } else if (roi.type === 'count' || roi.type === 'template') {
            const isCount = roi.type === 'count';
            const hasAsset = isCount ? Boolean(roi.count_config?.icon_hash) : Boolean(roi.template_config?.zip_hash);
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'count-cfg-btn';
            btn.textContent = isCount ? (hasAsset ? '画像済' : '画像選択') : (hasAsset ? 'ZIP済' : 'ZIP選択');
            btn.addEventListener('click', () => (isCount ? openCountModal(index) : openTemplateModal(index)));
            tdType.appendChild(btn);
        }

        const tdCoords = document.createElement('td');
        tdCoords.style.fontSize = '11px';
        const pctText = typeof roi.x_pct === 'number'
            ? `<br><span style="color:#666;">(${roi.x_pct.toFixed(1)}%, ${roi.y_pct.toFixed(1)}%, ${roi.w_pct.toFixed(1)}%, ${roi.h_pct.toFixed(1)}%)</span>`
            : '';
        tdCoords.innerHTML = `${roi.x},${roi.y},${roi.w},${roi.h}${pctText}`;

        const tdDel = document.createElement('td');
        tdDel.style.whiteSpace = 'nowrap';

        const reselectBtn = document.createElement('button');
        reselectBtn.type = 'button';
        reselectBtn.className = 'reselect-btn';
        reselectBtn.textContent = '再選択';
        reselectBtn.style.cssText = 'background:#fd7e14; padding:3px 7px; font-size:11px; margin-right:4px;';
        reselectBtn.addEventListener('click', () => startReselectRoi(index));

        const delBtn = document.createElement('button');
        delBtn.type = 'button';
        delBtn.className = 'del-btn';
        delBtn.textContent = '削除';
        delBtn.addEventListener('click', () => {
            if (reselectingRoiIndex === index) reselectingRoiIndex = null;
            if (colorPickState.active && colorPickState.roiIndex === index) {
                colorPickState = { active: false, kind: null, roiIndex: null };
            }
            rois.splice(index, 1);
            updateModeUi();
            updateRoiTable();
            redrawCanvas();
        });

        tdDel.append(reselectBtn, delBtn);
        tr.append(tdLabel, tdType, createColorCell(index, 'bg'), createColorCell(index, 'frame'), tdCoords, tdDel);
        roiTableBody.appendChild(tr);
    });
}

function openTemplateModal(index) {
    if (!templateModal || !rois[index]) return;
    editingTemplateRoiIndex = index;
    const roi = rois[index];
    const cfg = roi.template_config && typeof roi.template_config === 'object' ? roi.template_config : { zip_hash: null };

    if (templateModalTitle) templateModalTitle.textContent = `テンプレートZIP設定: ${roi.label}`;
    tempTemplateZipHash = cfg.zip_hash || null;
    tempTemplateZipFilename = null;

    if (templateZipStatus) {
        templateZipStatus.textContent = tempTemplateZipHash
            ? `設定済みZIP hash: ${tempTemplateZipHash}`
            : 'ZIP未設定（テンプレート画像群のZIPをアップロードしてください）';
    }
    if (templateZipInput) templateZipInput.value = '';
    templateModal.classList.add('open');
}

templateZipInput?.addEventListener('change', async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
        const data = await uploadFile('/upload-template-zip/', file, 'ZIPアップロードに失敗しました');
        if (!data.zip_hash) throw new Error('ZIPアップロードに失敗しました');
        tempTemplateZipHash = data.zip_hash;
        tempTemplateZipFilename = data.filename || file.name;
        if (templateZipStatus) {
            templateZipStatus.textContent = `ZIP登録完了: ${tempTemplateZipFilename} (hash: ${tempTemplateZipHash})`;
        }
    } catch (err) {
        if (templateZipStatus) templateZipStatus.textContent = `ZIPアップロードエラー: ${err}`;
    }
});

saveTemplateModalBtn?.addEventListener('click', () => {
    if (editingTemplateRoiIndex !== null && rois[editingTemplateRoiIndex]) {
        rois[editingTemplateRoiIndex].template_config = { zip_hash: tempTemplateZipHash };
        updateRoiTable();
    }
    templateModal?.classList.remove('open');
    editingTemplateRoiIndex = null;
});

cancelTemplateModalBtn?.addEventListener('click', () => {
    templateModal?.classList.remove('open');
    editingTemplateRoiIndex = null;
});

startIconCropBtn?.addEventListener('click', () => {
    if (!getActiveMediaElement()) {
        alert('先にテスト画像または動画を読み込んでください。');
        return;
    }
    countModal?.classList.remove('open');
    resetModes('iconCrop');
    isIconCropMode = true;
    updateModeUi();
});

iconUploadInput?.addEventListener('change', async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
        const data = await uploadFile('/upload-icon/', file, 'アイコンアップロードに失敗しました');
        if (data.icon_hash) {
            tempIconHash = data.icon_hash;
            if (iconPreviewImg) {
                iconPreviewImg.src = URL.createObjectURL(file);
                iconPreviewImg.style.display = 'block';
            }
            if (iconCropStatus) iconCropStatus.textContent = `アイコン登録完了 (hash: ${tempIconHash})`;
        }
    } catch (err) {
        if (iconCropStatus) iconCropStatus.textContent = `アイコンアップロードエラー: ${err}`;
    }
});

function openCandidateModal(roiIndex) {
    const roi = rois[roiIndex];
    if (!roi || !candidateModal) return;

    editingCandidateRoiIndex = roiIndex;
    const norm = normalizeCandidateConfig(roi.candidate_config, roi.type);
    tempCandidateHash = norm?.candidates_hash ?? null;
    tempCandidateFilename = norm?.filename ?? null;
    tempCandidateCount = norm?.candidate_count ?? 0;

    if (candidateModalTitle) candidateModalTitle.textContent = `候補リスト設定: ${roi.label || `roi_${roiIndex + 1}`}`;
    if (candidateTxtInput) candidateTxtInput.value = '';
    if (candidateTxtStatus) {
        if (tempCandidateHash) {
            const cntText = tempCandidateCount ? ` / ${tempCandidateCount}件` : '';
            const nameText = tempCandidateFilename || tempCandidateHash;
            candidateTxtStatus.textContent = `設定済み: ${nameText}${cntText} (hash: ${tempCandidateHash})`;
        } else {
            candidateTxtStatus.textContent = '未設定（1行1候補の .txt を選択してください）';
        }
    }
    candidateModal.classList.add('open');
}

function closeCandidateModal() {
    candidateModal?.classList.remove('open');
    editingCandidateRoiIndex = null;
    tempCandidateHash = null;
    tempCandidateFilename = null;
    tempCandidateCount = 0;
}

candidateTxtInput?.addEventListener('change', async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (candidateTxtStatus) candidateTxtStatus.textContent = 'アップロード中...';
    try {
        const data = await uploadFile('/upload-candidate-list/', file, '候補リストのアップロードに失敗しました');
        tempCandidateHash = data.candidates_hash;
        tempCandidateFilename = data.filename || file.name;
        tempCandidateCount = data.candidate_count || 0;
        if (candidateTxtStatus) {
            candidateTxtStatus.textContent = `読込完了: ${tempCandidateFilename} (${tempCandidateCount}件 / hash: ${tempCandidateHash})`;
        }
    } catch (err) {
        if (candidateTxtStatus) candidateTxtStatus.textContent = `エラー: ${err}`;
    }
});

cancelCandidateModalBtn?.addEventListener('click', closeCandidateModal);

saveCandidateModalBtn?.addEventListener('click', () => {
    if (editingCandidateRoiIndex !== null && rois[editingCandidateRoiIndex]) {
        const roi = rois[editingCandidateRoiIndex];
        roi.candidate_config = normalizeCandidateConfig(
            tempCandidateHash
                ? { candidates_hash: tempCandidateHash, filename: tempCandidateFilename, candidate_count: tempCandidateCount }
                : null,
            roi.type
        );
        updateRoiTable();
    }
    closeCandidateModal();
});