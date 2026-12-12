async function runVideoUploadAndProcess(videoFile) {
    selectedVideoFile = videoFile;
    if (getMediaDimensions().w && getMediaDimensions().h) {
        recalculateRoisForActiveMedia();
    }

    const fd = new FormData();
    fd.append('file', videoFile);
    fd.append('rois', JSON.stringify(rois));

    const upRes = await fetch('/upload/', { method: 'POST', body: fd });
    const upData = await upRes.json();
    if (!upRes.ok || !upData.hash) {
        throw new Error(upData.detail || '動画アップロードに失敗しました');
    }

    currentVideoHash = upData.hash;
    if (resultDiv) resultDiv.textContent = `動画保存完了 (${currentVideoHash})。OCR・カウント解析中...`;

    const procRes = await fetch(`/process/${currentVideoHash}`, { method: 'POST' });
    const procData = await procRes.json();
    if (!procRes.ok) {
        throw new Error(procData.detail || '動画解析に失敗しました');
    }

    const rows = Array.isArray(procData.results)
        ? procData.results
        : (Array.isArray(procData.data) ? procData.data : (Array.isArray(procData) ? procData : null));

    if (rows) {
        renderSpreadsheetGrid(rows);
    } else if (resultDiv) {
        resultDiv.textContent = JSON.stringify(procData, null, 2);
    }
}

if (testRunBtn) {
    testRunBtn.addEventListener('click', async () => {
        const videoFile = selectedVideoFile || (videoFileInput && videoFileInput.files && videoFileInput.files[0]) || null;
        const useVideo = activeMediaKind === 'video' || (activeMediaKind !== 'image' && Boolean(videoFile));

        testRunBtn.disabled = true;
        try {
            if (useVideo) {
                if (!videoFile) {
                    alert('先に解析用動画を選択してください。');
                    return;
                }
                if (resultDiv) resultDiv.textContent = '動画をアップロードして解析中...';
                await runVideoUploadAndProcess(videoFile);
                return;
            }

            if (!currentImageHash) {
                alert('先にテスト画像をアップロードしてください。');
                return;
            }
            if (getMediaDimensions().w && getMediaDimensions().h) {
                recalculateRoisForActiveMedia();
            }
            if (resultDiv) resultDiv.textContent = 'テスト画像で解析中...';

            const res = await fetch('/test-image/run', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ image_hash: currentImageHash, rois }),
            });
            const data = await res.json();
            if (!res.ok) {
                throw new Error(data.detail || 'テスト実行に失敗しました');
            }
            if (data && data.results) {
                renderSpreadsheetGrid(data.results);
            } else if (resultDiv) {
                resultDiv.textContent = JSON.stringify(data, null, 2);
            }
        } catch (err) {
            if (resultDiv) resultDiv.textContent = `実行エラー: ${err}`;
        } finally {
            testRunBtn.disabled = false;
        }
    });
}

if (uploadVideoBtn) {
    uploadVideoBtn.addEventListener('click', async () => {
        if (!selectedVideoFile) {
            alert('先に解析用動画を選択してください。');
            return;
        }
        if (getMediaDimensions().w && getMediaDimensions().h) {
            recalculateRoisForActiveMedia();
        }
        uploadVideoBtn.disabled = true;
        if (resultDiv) resultDiv.textContent = '動画とROI設定を保存中...';
        try {
            const fd = new FormData();
            fd.append('file', selectedVideoFile);
            fd.append('rois', JSON.stringify(rois));
            const res = await fetch('/upload/', { method: 'POST', body: fd });
            const data = await res.json();
            if (!res.ok) {
                throw new Error(data.detail || '動画保存に失敗しました');
            }
            currentVideoHash = data.hash;
            if (resultDiv) resultDiv.textContent = JSON.stringify(data, null, 2);
            if (data.status === 'success' && processVideoBtn) {
                processVideoBtn.style.display = 'block';
            }
        } catch (err) {
            if (resultDiv) resultDiv.textContent = `動画保存エラー: ${err}`;
        } finally {
            uploadVideoBtn.disabled = false;
        }
    });
}

if (processVideoBtn) {
    processVideoBtn.addEventListener('click', async () => {
        if (!currentVideoHash) return;
        processVideoBtn.disabled = true;
        if (resultDiv) resultDiv.textContent = '動画OCR・カウント解析中...';
        try {
            const res = await fetch(`/process/${currentVideoHash}`, { method: 'POST' });
            const data = await res.json();
            if (!res.ok) {
                throw new Error(data.detail || '動画解析に失敗しました');
            }
            const rows = Array.isArray(data.results)
                ? data.results
                : (Array.isArray(data.data) ? data.data : (Array.isArray(data) ? data : null));

            if (rows) {
                renderSpreadsheetGrid(rows);
            } else if (resultDiv) {
                resultDiv.textContent = JSON.stringify(data, null, 2);
            }
        } catch (err) {
            if (resultDiv) resultDiv.textContent = `動画解析エラー: ${err}`;
        } finally {
            processVideoBtn.disabled = false;
        }
    });
}

function normalizeRowsForGrid(results) {
    if (Array.isArray(results)) {
        return JSON.parse(JSON.stringify(results));
    }
    if (results && typeof results === 'object') {
        const data = {};
        const details = {};
        Object.entries(results).forEach(([label, info]) => {
            if (info && typeof info === 'object' && 'value' in info) {
                data[label] = info.value;
                details[label] = {
                    confidence: info.confidence,
                    low_confidence: Boolean(info.low_confidence),
                };
            } else {
                data[label] = info;
            }
        });
        return [{ timestamp_sec: null, frame_idx: null, data, details }];
    }
    return [];
}

function renderSpreadsheetGrid(results) {
    editableResults = normalizeRowsForGrid(results);
    if (!resultDiv) return;
    resultDiv.innerHTML = '';

    if (editableResults.length === 0) {
        resultDiv.textContent = '表示する解析結果がありません。';
        return;
    }

    const isImageSingleRow = editableResults.length === 1
        && editableResults[0].timestamp_sec === null
        && editableResults[0].frame_idx === null;

    const toolbar = document.createElement('div');
    toolbar.style.cssText = 'display:flex; gap:8px; align-items:center; margin-bottom:8px; flex-wrap:wrap;';

    if (!isImageSingleRow && currentVideoHash) {
        const saveHtmlBtn = document.createElement('button');
        saveHtmlBtn.type = 'button';
        saveHtmlBtn.textContent = '📄 修正内容で共有HTMLを生成';
        saveHtmlBtn.style.cssText = 'background:#198754; color:#fff; border:none; padding:6px 12px; border-radius:4px; cursor:pointer; font-size:12px;';
        saveHtmlBtn.addEventListener('click', saveEditedResultsAndGenerateHtml);

        const shareLinkBox = document.createElement('span');
        shareLinkBox.id = 'shareUrlBox';
        shareLinkBox.style.fontSize = '12px';
        shareLinkBox.innerHTML = `共有URL: <a href="/share/${currentVideoHash}" target="_blank">/share/${currentVideoHash}</a>`;

        toolbar.appendChild(saveHtmlBtn);
        toolbar.appendChild(shareLinkBox);
        resultDiv.appendChild(toolbar);
    }

    const labels = [];
    editableResults.forEach((row) => {
        Object.keys(row.data || {}).forEach((k) => {
            if (!labels.includes(k)) labels.push(k);
        });
    });

    const headers = isImageSingleRow ? labels : ['timestamp_sec', 'frame_idx', ...labels];
    const table = document.createElement('table');
    table.style.cssText = 'border-collapse:collapse; width:100%; font-size:12px; background:#fff;';

    const thead = document.createElement('thead');
    const trHead = document.createElement('tr');
    headers.forEach((h) => {
        const th = document.createElement('th');
        th.textContent = h;
        th.style.cssText = 'border:1px solid #ccc; padding:6px 8px; background:#f1f3f5; text-align:left;';
        trHead.appendChild(th);
    });
    thead.appendChild(trHead);
    table.appendChild(thead);

    const tbody = document.createElement('tbody');
    editableResults.forEach((row, rIdx) => {
        const tr = document.createElement('tr');

        if (!isImageSingleRow) {
            const tdTs = document.createElement('td');
            tdTs.style.cssText = 'border:1px solid #ccc; padding:6px 8px; white-space:nowrap;';
            const seekBtn = document.createElement('button');
            seekBtn.type = 'button';
            seekBtn.textContent = `${row.timestamp_sec}s`;
            seekBtn.style.cssText = 'background:none; border:none; color:#0d6efd; text-decoration:underline; cursor:pointer; padding:0; font-size:12px;';
            seekBtn.addEventListener('click', () => seekVideoToTimestamp(row.timestamp_sec));
            tdTs.appendChild(seekBtn);
            tr.appendChild(tdTs);

            const tdFrame = document.createElement('td');
            tdFrame.textContent = row.frame_idx ?? '';
            tdFrame.style.cssText = 'border:1px solid #ccc; padding:6px 8px;';
            tr.appendChild(tdFrame);
        }

        labels.forEach((lbl) => {
            const td = document.createElement('td');
            const val = (row.data && row.data[lbl] !== undefined) ? row.data[lbl] : '';
            const detail = row.details && row.details[lbl];
            const isLow = Boolean(detail && detail.low_confidence);
            const bgColor = isLow ? '#fff3cd' : '#fff';

            td.style.cssText = `border:1px solid #ccc; padding:2px; min-width:80px; background:${bgColor};`;

            const input = document.createElement('input');
            input.type = 'text';
            input.value = String(val);
            input.style.cssText = 'width:100%; box-sizing:border-box; border:none; background:transparent; padding:4px 6px; font-size:12px; color:#000;';
            if (detail && typeof detail.confidence === 'number') {
                input.title = `信頼度: ${detail.confidence}%`;
            }

            input.addEventListener('input', () => {
                const nextText = input.value;
                editableResults[rIdx].data = editableResults[rIdx].data || {};
                const prevVal = editableResults[rIdx].data[lbl];
                editableResults[rIdx].data[lbl] = (typeof prevVal === 'number' && nextText.trim() !== '' && !Number.isNaN(Number(nextText)))
                    ? Number(nextText)
                    : nextText;
            });

            td.appendChild(input);
            tr.appendChild(td);
        });

        tbody.appendChild(tr);
    });

    table.appendChild(tbody);
    resultDiv.appendChild(table);
}

async function saveEditedResultsAndGenerateHtml() {
    if (!currentVideoHash) {
        alert('動画ハッシュが見つかりません。');
        return;
    }
    try {
        const res = await fetch(`/process/${currentVideoHash}/save-edited`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ results: editableResults }),
        });
        const data = await res.json();
        if (!res.ok) {
            throw new Error(data.detail || '保存に失敗しました');
        }
        const box = document.getElementById('shareUrlBox');
        if (box && data.share_url) {
            box.innerHTML = `保存＆HTML生成完了: <a href="${data.share_url}" target="_blank">${location.origin}${data.share_url}</a>`;
        }
    } catch (err) {
        alert(`共有HTML生成エラー: ${err}`);
    }
}

updateModeUi();