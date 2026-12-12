function updateModeUi() {
    isDrawingMode = true;
    if (canvas) {
        canvas.classList.add('drawing-active');
        canvas.style.pointerEvents = 'auto';
        canvas.style.cursor = 'crosshair';
    }
    if (!modeStatus) return;

    if (colorPickState.active && rois[colorPickState.roiIndex]) {
        const label = rois[colorPickState.roiIndex].label || `roi_${colorPickState.roiIndex + 1}`;
        const kindLabel = colorPickState.kind === 'frame' ? 'フレーム色' : '背景色';
        modeStatus.textContent = `現在の状態: 【「${label}」の${kindLabel}スポイト（画像上をクリック）】`;
        modeStatus.style.color = '#0d6efd';
    } else if (reselectingRoiIndex !== null && rois[reselectingRoiIndex]) {
        modeStatus.textContent = `現在の状態: 【「${rois[reselectingRoiIndex].label}」の領域を再選択中】`;
        modeStatus.style.color = '#fd7e14';
    } else if (isIconCropMode) {
        modeStatus.textContent = '現在の状態: 【カウント用アイコン切り出しモード】（ドラッグでアイコン選択）';
        modeStatus.style.color = '#0066cc';
    } else {
        modeStatus.textContent = '現在の状態: 【領域選択モード（常時ON）】（ドラッグで枠作成）';
        modeStatus.style.color = '#28a745';
    }
}

function sampleMediaColorAtCanvasPos(canvasX, canvasY) {
    const dim = getMediaDimensions();
    if (!dim.w || !dim.h || !canvas) return null;

    const px = clamp(Math.round((canvasX / canvas.width) * dim.w), 0, dim.w - 1);
    const py = clamp(Math.round((canvasY / canvas.height) * dim.h), 0, dim.h - 1);

    const off = document.createElement('canvas');
    off.width = dim.w;
    off.height = dim.h;
    const octx = off.getContext('2d', { willReadFrequently: true });
    if (!octx) return null;

    if (activeMediaKind === 'video' && videoPreview && videoPreview.readyState >= 2) {
        octx.drawImage(videoPreview, 0, 0, dim.w, dim.h);
    } else if (imagePreview && imagePreview.naturalWidth > 0) {
        octx.drawImage(imagePreview, 0, 0, dim.w, dim.h);
    } else {
        return null;
    }

    const [r, g, b] = octx.getImageData(px, py, 1, 1).data;
    return rgbToHex(r, g, b);
}

async function pickColorWithLoupeOrCanvas(clientX, clientY) {
    if ('EyeDropper' in window) {
        try {
            const dropper = new window.EyeDropper();
            const res = await dropper.open();
            const hex = normalizeHexColor(res && res.sRGBHex);
            if (hex) return hex;
        } catch (err) {
            if (err && err.name === 'AbortError') return null;
        }
    }
    if (!canvas) return null;
    const rect = canvas.getBoundingClientRect();
    const cx = clientX - rect.left;
    const cy = clientY - rect.top;
    return sampleMediaColorAtCanvasPos(cx, cy);
}

function getCanvasPoint(e) {
    const rect = canvas.getBoundingClientRect();
    const rawX = (e.clientX - rect.left) * (canvas.width / rect.width);
    const rawY = (e.clientY - rect.top) * (canvas.height / rect.height);
    return {
        x: clamp(rawX, 0, canvas.width),
        y: clamp(rawY, 0, canvas.height),
    };
}

if (canvas) {
    canvas.addEventListener('mousedown', async (e) => {

        // mousedown 内でドラッグ開始するとき
        isDragging = true;
        setAutoHideRightPanel(true);
        
        if (colorPickState.active) {
            e.preventDefault();
            const pickedHex = await pickColorWithLoupeOrCanvas(e.clientX, e.clientY);
            const { kind, roiIndex } = colorPickState;
            colorPickState = { active: false, kind: null, roiIndex: null };
            updateModeUi();

            if (pickedHex && roiIndex !== null && rois[roiIndex]) {
                const propKey = kind === 'frame' ? 'frame_color' : 'bg_color';
                rois[roiIndex][propKey] = pickedHex;
                updateRoiTable();
                redrawCanvas();
            }
            return;
        }

        if (e.button !== 0) return;
        if (!isDrawingMode && !isIconCropMode && reselectingRoiIndex === null) return;
        e.preventDefault();
        const pt = getCanvasPoint(e);
        startX = pt.x;
        startY = pt.y;
        lastX = pt.x;
        lastY = pt.y;
        isDragging = true;
    });
}

window.addEventListener('mousemove', (e) => {
    if (!isDragging || !ctx) return;
    const pt = getCanvasPoint(e);
    lastX = pt.x;
    lastY = pt.y;
    redrawCanvas();
    const color = isIconCropMode
        ? '#0066cc'
        : (reselectingRoiIndex !== null && rois[reselectingRoiIndex]
            ? rois[reselectingRoiIndex].color
            : getSelectedTypeMeta().color);
    drawRect(startX, startY, pt.x - startX, pt.y - startY, color, 'dash');
});

async function uploadCroppedIcon(x, y, w, h) {
    const tempCanvas = document.createElement('canvas');
    tempCanvas.width = w;
    tempCanvas.height = h;
    const tctx = tempCanvas.getContext('2d');
    if (!tctx) return;

    if (activeMediaKind === 'image' && imagePreview) {
        tctx.drawImage(imagePreview, x, y, w, h, 0, 0, w, h);
    } else if (activeMediaKind === 'video' && videoPreview) {
        tctx.drawImage(videoPreview, x, y, w, h, 0, 0, w, h);
    } else {
        return;
    }

    const blob = await new Promise((resolve) => tempCanvas.toBlob(resolve, 'image/png'));
    if (!blob) return;

    const fd = new FormData();
    fd.append('file', blob, 'cropped_icon.png');
    const res = await fetch('/upload-icon/', { method: 'POST', body: fd });
    const data = await res.json();
    if (res.ok && data.icon_hash) {
        tempIconHash = data.icon_hash;
        if (iconPreviewImg) {
            iconPreviewImg.src = URL.createObjectURL(blob);
            iconPreviewImg.style.display = 'block';
        }
        if (iconCropStatus) {
            iconCropStatus.textContent = `切り出しアイコン登録完了 (hash: ${tempIconHash})`;
        }
    }
    if (countModal) countModal.classList.add('open');
}

async function finishCanvasDrag(e) {
    if (!isDragging) return;
    isDragging = false;
    setAutoHideRightPanel(false);

    const pt = (e && typeof e.clientX === 'number') ? getCanvasPoint(e) : { x: lastX, y: lastY };
    const x = Math.round(Math.min(startX, pt.x));
    const y = Math.round(Math.min(startY, pt.y));
    const w = Math.round(Math.abs(pt.x - startX));
    const h = Math.round(Math.abs(pt.y - startY));

    if (w < 6 || h < 6) {
        redrawCanvas();
        return;
    }

    if (isIconCropMode) {
        isIconCropMode = false;
        updateModeUi();
        redrawCanvas();
        await uploadCroppedIcon(x, y, w, h);
        return;
    }

    const cw = (canvas && canvas.width) || 1;
    const ch = (canvas && canvas.height) || 1;

    if (reselectingRoiIndex !== null && rois[reselectingRoiIndex]) {
        const target = rois[reselectingRoiIndex];
        target.x = x;
        target.y = y;
        target.w = w;
        target.h = h;
        target.x_pct = roundPct((x / cw) * 100);
        target.y_pct = roundPct((y / ch) * 100);
        target.w_pct = roundPct((w / cw) * 100);
        target.h_pct = roundPct((h / ch) * 100);
        reselectingRoiIndex = null;
        updateModeUi();
        updateRoiTable();
        redrawCanvas();
        return;
    }

    const meta = getSelectedTypeMeta();
    const label = (labelInput && labelInput.value.trim()) || `area_${labelCounter}`;
    const item = {
        x,
        y,
        w,
        h,
        x_pct: roundPct((x / cw) * 100),
        y_pct: roundPct((y / ch) * 100),
        w_pct: roundPct((w / cw) * 100),
        h_pct: roundPct((h / ch) * 100),
        label,
        color: meta.color,
        type: meta.type,
        bg_color: null,
        frame_color: null,
        count_config: meta.type === 'count' ? { icon_hash: null } : null,
        template_config: meta.type === 'template' ? { zip_hash: null } : null,
        candidate_config: normalizeCandidateConfig(null, meta.type),
    };
    rois.push(item);
    labelCounter++;
    if (labelInput) {
        labelInput.value = `area_${labelCounter}`;
    }
    updateRoiTable();
    redrawCanvas();
}

window.addEventListener('mouseup', finishCanvasDrag);

function switchMediaTab(kind) {
    const isImage = kind === 'image';
    if (tabImageBtn) tabImageBtn.classList.toggle('active', isImage);
    if (tabVideoBtn) tabVideoBtn.classList.toggle('active', !isImage);
    if (imageTabPanel) imageTabPanel.classList.toggle('active', isImage);
    if (videoTabPanel) videoTabPanel.classList.toggle('active', !isImage);

    activeMediaKind = kind;
    if (isImage) {
        if (videoPreview) {
            videoPreview.pause();
            videoPreview.style.display = 'none';
        }
        if (playPauseBtn) playPauseBtn.textContent = '▶ 再生';
        if (videoControlsBar) videoControlsBar.classList.remove('visible');

        if (imagePreview && imagePreview.getAttribute('src')) {
            imagePreview.style.display = 'block';
            if (leftPanel) leftPanel.style.display = 'block';
            if (typeof syncRightPanelDrawer === 'function') {
                syncRightPanelDrawer();
            }
            if (mediaInfo) {
                mediaInfo.textContent = `テスト画像 (${imagePreview.naturalWidth} x ${imagePreview.naturalHeight})`;
            }
            syncCanvasSize();
        }
    } else {
        if (imagePreview) imagePreview.style.display = 'none';
        if (videoPreview && videoPreview.getAttribute('src')) {
            videoPreview.style.display = 'block';
            if (videoControlsBar) videoControlsBar.classList.add('visible');
            if (leftPanel) leftPanel.style.display = 'block';
            if (mediaInfo) {
                mediaInfo.textContent = `動画 (${videoPreview.videoWidth} x ${videoPreview.videoHeight})`;
            }
            syncCanvasSize();
        }
    }

    isIconCropMode = false;
    colorPickState = { active: false, kind: null, roiIndex: null };
    updateModeUi();
}

if (tabImageBtn) {
    tabImageBtn.addEventListener('click', () => switchMediaTab('image'));
}
if (tabVideoBtn) {
    tabVideoBtn.addEventListener('click', () => switchMediaTab('video'));
}

if (testImageFileInput) {
    testImageFileInput.addEventListener('change', async (e) => {
        const file = e.target.files[0];
        if (!file) return;

        switchMediaTab('image');
        if (imagePreview) imagePreview.style.display = 'block';
        if (leftPanel) leftPanel.style.display = 'block';
        if (processVideoBtn) processVideoBtn.style.display = 'none';

        const url = URL.createObjectURL(file);
        if (imagePreview) {
            imagePreview.onload = () => {
                if (mediaInfo) {
                    mediaInfo.textContent = `テスト画像: ${file.name} (${imagePreview.naturalWidth} x ${imagePreview.naturalHeight})`;
                }
                if (rois.length > 0) {
                    recalculateRoisForActiveMedia();
                    updateRoiTable();
                }
                syncCanvasSize();
            };
            imagePreview.src = url;
        }

        const fd = new FormData();
        fd.append('file', file);
        try {
            const res = await fetch('/test-image/', { method: 'POST', body: fd });
            const data = await res.json();
            currentImageHash = data.image_hash;
            if (resultDiv) resultDiv.textContent = `テスト画像を登録しました (hash: ${currentImageHash})`;
        } catch (err) {
            if (resultDiv) resultDiv.textContent = `テスト画像アップロードエラー: ${err}`;
        }
    });
}

if (videoFileInput) {
    videoFileInput.addEventListener('change', (e) => {
        const file = e.target.files[0];
        if (!file) return;

        selectedVideoFile = file;
        switchMediaTab('video');
        if (videoPreview) videoPreview.style.display = 'block';
        if (videoControlsBar) videoControlsBar.classList.add('visible');
        if (leftPanel) leftPanel.style.display = 'block';
        if (processVideoBtn) processVideoBtn.style.display = 'none';

        if (videoPreview) {
            videoPreview.src = URL.createObjectURL(file);
        }
    });
}

if (playPauseBtn && videoPreview) {
    playPauseBtn.addEventListener('click', () => {
        if (!videoPreview.src) return;
        if (videoPreview.paused) {
            videoPreview.play();
        } else {
            videoPreview.pause();
        }
    });
}

if (videoPreview) {
    videoPreview.addEventListener('play', () => {
        if (playPauseBtn) playPauseBtn.textContent = '⏸ 停止';
    });

    videoPreview.addEventListener('pause', () => {
        if (playPauseBtn) playPauseBtn.textContent = '▶ 再生';
    });

    videoPreview.addEventListener('loadedmetadata', () => {
        const dur = videoPreview.duration || 0;
        if (seekBar) {
            seekBar.max = dur > 0 ? dur : 100;
            seekBar.value = 0;
        }
        if (timeDisplay) {
            timeDisplay.textContent = `0.0s / ${dur.toFixed(1)}s`;
        }
        if (activeMediaKind === 'video') {
            if (videoControlsBar) videoControlsBar.classList.add('visible');
            if (mediaInfo) {
                mediaInfo.textContent = `動画: ${selectedVideoFile ? selectedVideoFile.name : ''} (${videoPreview.videoWidth} x ${videoPreview.videoHeight})`;
            }
            if (rois.length > 0) {
                recalculateRoisForActiveMedia();
                updateRoiTable();
            }
            syncCanvasSize();
        }
    });

    videoPreview.addEventListener('timeupdate', () => {
        const cur = videoPreview.currentTime || 0;
        const dur = videoPreview.duration || 0;
        if (!isSeeking && seekBar) {
            seekBar.value = cur;
        }
        if (timeDisplay) {
            timeDisplay.textContent = `${cur.toFixed(1)}s / ${dur.toFixed(1)}s`;
        }
    });
}

if (seekBar) {
    seekBar.addEventListener('input', () => {
        isSeeking = true;
        const targetTime = parseFloat(seekBar.value) || 0;
        const dur = (videoPreview && videoPreview.duration) || 0;
        if (timeDisplay) {
            timeDisplay.textContent = `${targetTime.toFixed(1)}s / ${dur.toFixed(1)}s`;
        }
    });

    seekBar.addEventListener('change', () => {
        const targetTime = parseFloat(seekBar.value) || 0;
        if (videoPreview) {
            videoPreview.currentTime = targetTime;
        }
        isSeeking = false;
    });
}

function seekVideoToTimestamp(sec) {
    if (!videoPreview || !videoPreview.src) return;
    switchMediaTab('video');
    const target = Math.max(0, Number(sec) || 0);
    videoPreview.currentTime = target;
    if (seekBar) seekBar.value = target;
    if (timeDisplay) {
        const dur = videoPreview.duration || 0;
        timeDisplay.textContent = `${target.toFixed(1)}s / ${dur.toFixed(1)}s`;
    }
}