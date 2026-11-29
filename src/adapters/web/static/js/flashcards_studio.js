/* Study Reviewer — Estúdio Multimídia, Importador .apkg e Arena Anki FSRS-4.5 */
(function () {
    "use strict";

    const mediaState = {
        front: [],
        back: []
    };

    const recorderState = {
        activeSide: null,
        mediaRecorder: null,
        stream: null,
        chunks: []
    };

    function showStudioFeedback(msg, isError) {
        const el = document.getElementById("studio-feedback");
        if (!el) return;
        el.textContent = msg;
        el.classList.remove("hidden", "border-rose-600", "text-rose-200", "border-emerald-600", "text-emerald-200");
        if (isError) {
            el.classList.add("border-rose-600", "text-rose-200");
        } else {
            el.classList.add("border-emerald-600", "text-emerald-200");
        }
    }

    window.switchStudioTab = function (tab) {
        ["single", "batch", "apkg"].forEach(function (name) {
            const panel = document.getElementById("studio-panel-" + name);
            const btn = document.getElementById("studio-tab-btn-" + name);
            if (panel) panel.classList.toggle("hidden", name !== tab);
            if (btn) {
                btn.classList.toggle("bg-[#c89b3c]", name === tab);
                btn.classList.toggle("text-[#0c0908]", name === tab);
                btn.classList.toggle("text-[#a39276]", name !== tab);
            }
        });
    };

    function renderMediaTray(side) {
        const tray = document.getElementById("media-tray-" + side);
        if (!tray) return;
        tray.innerHTML = "";
        mediaState[side].forEach(function (item, idx) {
            const box = document.createElement("div");
            box.className = "p-2 rounded-lg bg-[#0c0908] border border-[#785a28]/70 flex items-center gap-2";
            if (item.media_type === "image") {
                const img = document.createElement("img");
                img.src = item.preview_url;
                img.alt = item.filename;
                img.className = "w-16 h-16 object-cover rounded";
                box.appendChild(img);
            } else {
                const audio = document.createElement("audio");
                audio.controls = true;
                audio.src = item.preview_url;
                audio.className = "h-8 max-w-[200px]";
                box.appendChild(audio);
            }
            const rm = document.createElement("button");
            rm.type = "button";
            rm.textContent = "✕";
            rm.className = "text-xs text-rose-400 hover:text-rose-200 px-1.5";
            rm.onclick = function () {
                mediaState[side].splice(idx, 1);
                renderMediaTray(side);
            };
            box.appendChild(rm);
            tray.appendChild(box);
        });
    }

    async function presignAndUploadMedia(file, mediaType) {
        const rawMime = file.type || (mediaType === "image" ? "image/png" : "audio/webm");
        const mimeType = rawMime.split(";")[0].trim().toLowerCase();
        const filename = file.name || (mediaType === "image" ? "clipboard.png" : "recording.webm");
        const presignRes = await fetch("/api/v1/media/presign-upload", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                media_type: mediaType,
                mime_type: mimeType,
                filename: filename,
                size_bytes: file.size
            })
        });
        if (!presignRes.ok) {
            const err = await presignRes.json().catch(function () { return {}; });
            throw new Error(err.detail || "Falha ao solicitar URL de upload.");
        }
        const spec = await presignRes.json();
        const putRes = await fetch(spec.upload_url, {
            method: spec.method || "PUT",
            headers: { "Content-Type": spec.content_type },
            body: file
        });
        if (!putRes.ok) {
            throw new Error("Falha ao enviar arquivo de mídia.");
        }
        return {
            key: spec.key,
            media_type: mediaType,
            mime_type: spec.content_type,
            filename: filename,
            size_bytes: file.size,
            preview_url: spec.preview_url
        };
    }

    window.handleMediaFileSelect = async function (event, side, mediaType) {
        const input = event.target;
        const files = Array.from(input.files || []);
        for (const f of files) {
            try {
                const uploaded = await presignAndUploadMedia(f, mediaType);
                mediaState[side].push(uploaded);
                renderMediaTray(side);
                showStudioFeedback("Mídia anexada com sucesso.", false);
            } catch (err) {
                showStudioFeedback(err.message || "Erro no upload da mídia.", true);
            }
        }
        input.value = "";
    };

    window.toggleAudioRecording = async function (side) {
        const btn = document.getElementById("btn-record-" + side);
        if (recorderState.mediaRecorder && recorderState.mediaRecorder.state === "recording") {
            recorderState.mediaRecorder.stop();
            return;
        }
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
            showStudioFeedback("Gravação de áudio via microfone indisponível neste navegador.", true);
            return;
        }
        try {
            const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
            const candidates = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"];
            const chosenMime = candidates.find(function (m) {
                return typeof MediaRecorder !== "undefined" && MediaRecorder.isTypeSupported(m);
            }) || "";
            const recorder = chosenMime ? new MediaRecorder(stream, { mimeType: chosenMime }) : new MediaRecorder(stream);
            recorderState.activeSide = side;
            recorderState.mediaRecorder = recorder;
            recorderState.stream = stream;
            recorderState.chunks = [];

            recorder.ondataavailable = function (ev) {
                if (ev.data && ev.data.size > 0) recorderState.chunks.push(ev.data);
            };
            recorder.onstop = async function () {
                const recType = recorder.mimeType || "audio/webm";
                const blob = new Blob(recorderState.chunks, { type: recType });
                stream.getTracks().forEach(function (t) { t.stop(); });
                if (btn) btn.textContent = "🎙️ Gravar Voz";
                try {
                    const ext = recType.includes("ogg") ? "ogg" : (recType.includes("mp4") ? "m4a" : "webm");
                    const audioFile = new File([blob], "voz_" + Date.now() + "." + ext, { type: recType });
                    const uploaded = await presignAndUploadMedia(audioFile, "audio");
                    mediaState[recorderState.activeSide].push(uploaded);
                    renderMediaTray(recorderState.activeSide);
                    showStudioFeedback("Áudio gravado e anexado ao cartão.", false);
                } catch (err) {
                    showStudioFeedback(err.message || "Erro ao enviar gravação.", true);
                }
            };
            recorder.start();
            if (btn) btn.textContent = "⏹️ Parar Gravação";
        } catch (err) {
            showStudioFeedback("Permissão de microfone negada ou erro de hardware.", true);
        }
    };

    function setupClipboardImagePaste(textareaId, side) {
        const el = document.getElementById(textareaId);
        if (!el) return;
        el.addEventListener("paste", async function (ev) {
            const items = Array.from((ev.clipboardData && ev.clipboardData.items) || []);
            const imgItem = items.find(function (item) {
                return item.kind === "file" && item.type.startsWith("image/");
            });
            if (!imgItem) return;
            ev.preventDefault();
            const blob = imgItem.getAsFile();
            if (!blob) return;
            try {
                const uploaded = await presignAndUploadMedia(blob, "image");
                mediaState[side].push(uploaded);
                renderMediaTray(side);
                showStudioFeedback("Imagem colada da área de transferência!", false);
            } catch (err) {
                showStudioFeedback(err.message || "Falha ao colar imagem.", true);
            }
        });
    }

    window.submitSingleFlashcard = async function () {
        const deckEl = document.getElementById("card-deck-select");
        const frontEl = document.getElementById("card-front-text");
        const backEl = document.getElementById("card-back-text");
        const tagsEl = document.getElementById("card-tags-input");
        const autoplayEl = document.getElementById("card-autoplay");
        if (!deckEl || !deckEl.value) {
            showStudioFeedback("Selecione ou crie um baralho antes de salvar.", true);
            return;
        }
        const rawTags = (tagsEl && tagsEl.value ? tagsEl.value : "").replace(/,/g, " ").split(/\s+/).filter(Boolean);
        const stripPreview = function (items) {
            return items.map(function (m) {
                return {
                    key: m.key,
                    media_type: m.media_type,
                    mime_type: m.mime_type,
                    filename: m.filename,
                    size_bytes: m.size_bytes
                };
            });
        };
        const res = await fetch("/api/v1/flashcards", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                deck_id: deckEl.value,
                front_text: frontEl ? frontEl.value : "",
                back_text: backEl ? backEl.value : "",
                front_media: stripPreview(mediaState.front),
                back_media: stripPreview(mediaState.back),
                tags: rawTags,
                autoplay_audio: autoplayEl ? autoplayEl.checked : true
            })
        });
        if (!res.ok) {
            const err = await res.json().catch(function () { return {}; });
            showStudioFeedback(err.detail || "Falha ao salvar flashcard.", true);
            return;
        }
        if (frontEl) frontEl.value = "";
        if (backEl) backEl.value = "";
        if (tagsEl) tagsEl.value = "";
        mediaState.front = [];
        mediaState.back = [];
        renderMediaTray("front");
        renderMediaTray("back");
        showStudioFeedback("Flashcard salvo no baralho com sucesso!", false);
    };

    window.submitBatchFlashcards = async function () {
        const deckEl = document.getElementById("batch-deck-select");
        const csvEl = document.getElementById("batch-csv-text");
        if (!deckEl || !deckEl.value) {
            showStudioFeedback("Selecione um baralho de destino.", true);
            return;
        }
        const res = await fetch("/api/v1/flashcards/batch", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                deck_id: deckEl.value,
                items: [],
                csv_text: csvEl ? csvEl.value : ""
            })
        });
        if (!res.ok) {
            const err = await res.json().catch(function () { return {}; });
            showStudioFeedback(err.detail || "Falha ao importar lote.", true);
            return;
        }
        const data = await res.json();
        if (csvEl) csvEl.value = "";
        showStudioFeedback(data.created_count + " flashcards importados com sucesso!", false);
    };

    window.submitApkgImport = async function () {
        const fileEl = document.getElementById("apkg-file-input");
        const parentEl = document.getElementById("apkg-parent-select");
        const btn = document.getElementById("btn-import-apkg");
        if (!fileEl || !fileEl.files || !fileEl.files.length) {
            showStudioFeedback("Escolha um arquivo .apkg para importar.", true);
            return;
        }
        const form = new FormData();
        form.append("file", fileEl.files[0]);
        if (parentEl && parentEl.value) {
            form.append("target_parent_deck_id", parentEl.value);
        }
        if (btn) btn.disabled = true;
        try {
            const res = await fetch("/api/v1/decks/import-apkg", { method: "POST", body: form });
            const data = await res.json().catch(function () { return {}; });
            if (!res.ok) {
                showStudioFeedback(data.detail || "Falha ao importar pacote .apkg.", true);
                return;
            }
            fileEl.value = "";
            showStudioFeedback(
                "Pacote importado: " + data.cards_imported + " cartões, " +
                data.decks_created + " baralhos criados e " + data.media_uploaded + " mídias extraídas.",
                false
            );
        } finally {
            if (btn) btn.disabled = false;
        }
    };

    window.toggleDeckBranch = function (deckId, btn) {
        const rows = document.querySelectorAll('.deck-row[data-parent-id="' + deckId + '"]');
        let collapsed = false;
        rows.forEach(function (row) {
            row.classList.toggle("hidden");
            collapsed = row.classList.contains("hidden");
        });
        if (btn) btn.textContent = collapsed ? "▸" : "▾";
    };

    window.openDeckConfigModal = function (id, name, newLim, revLim, ret, learnSteps, relearnSteps) {
        const modal = document.getElementById("modal-config-deck");
        if (!modal) return;
        document.getElementById("cfg-deck-id").value = id;
        document.getElementById("cfg-deck-name").value = name;
        document.getElementById("cfg-new-limit").value = newLim;
        document.getElementById("cfg-rev-limit").value = revLim;
        document.getElementById("cfg-ret").value = ret;
        document.getElementById("cfg-learn-steps").value = learnSteps;
        document.getElementById("cfg-relearn-steps").value = relearnSteps;
        modal.classList.remove("hidden");
    };

    window.saveDeckConfig = async function (ev) {
        ev.preventDefault();
        const id = document.getElementById("cfg-deck-id").value;
        const res = await fetch("/api/v1/decks/" + id, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                name: document.getElementById("cfg-deck-name").value,
                new_cards_per_day: parseInt(document.getElementById("cfg-new-limit").value, 10),
                max_reviews_per_day: parseInt(document.getElementById("cfg-rev-limit").value, 10),
                desired_retention: parseFloat(document.getElementById("cfg-ret").value),
                learning_steps: document.getElementById("cfg-learn-steps").value,
                relearning_steps: document.getElementById("cfg-relearn-steps").value
            })
        });
        if (res.ok) {
            window.location.reload();
        } else {
            alert("Erro ao salvar configurações do baralho.");
        }
    };

    window.deleteDeckFromHub = async function (id, name) {
        if (!confirm('Excluir o baralho "' + name + '" e todos os seus sub-baralhos e flashcards?')) return;
        const res = await fetch("/api/v1/decks/" + id, { method: "DELETE" });
        if (res.ok) window.location.reload();
    };

    window.toggleSuspendBrowser = async function (cardId) {
        const res = await fetch("/api/v1/flashcards/" + cardId + "/suspend", { method: "POST" });
        if (res.ok) window.location.reload();
    };

    window.deleteCardBrowser = async function (cardId) {
        if (!confirm("Excluir permanentemente este flashcard?")) return;
        const res = await fetch("/api/v1/flashcards/" + cardId, { method: "DELETE" });
        if (res.ok) window.location.reload();
    };

    window.replayFlashcardAudio = function () {
        const audios = document.querySelectorAll("#active-flashcard-stage audio");
        audios.forEach(function (audioEl) {
            const backRegion = document.getElementById("flashcard-back-region");
            if (audioEl.classList.contains("flashcard-audio-back") && backRegion && backRegion.classList.contains("hidden")) {
                return;
            }
            audioEl.currentTime = 0;
            audioEl.play().catch(function () {});
        });
    };

    window.revealFlashcardAnswer = function () {
        const revealBox = document.getElementById("flashcard-reveal-box");
        const backRegion = document.getElementById("flashcard-back-region");
        if (revealBox) revealBox.classList.add("hidden");
        if (backRegion) backRegion.classList.remove("hidden");
        const stageCard = document.querySelector("#active-flashcard-stage article");
        if (stageCard && stageCard.dataset.autoplay === "true") {
            const backAudios = document.querySelectorAll(".flashcard-audio-back");
            if (backAudios.length > 0) {
                backAudios[0].play().catch(function () {});
            }
        }
    };

    window.openQuickEditModal = function () {
        const modal = document.getElementById("modal-quick-edit-card");
        if (modal) modal.classList.remove("hidden");
    };

    window.closeQuickEditModal = function () {
        const modal = document.getElementById("modal-quick-edit-card");
        if (modal) modal.classList.add("hidden");
    };

    function initStudyStageHooks() {
        if (typeof window.applyRpgMarkdownAll === "function") {
            window.applyRpgMarkdownAll(document.getElementById("flashcard-study-container") || document);
        }
        const stageCard = document.querySelector("#active-flashcard-stage article");
        if (stageCard && stageCard.dataset.autoplay === "true") {
            const frontAudios = document.querySelectorAll(".flashcard-audio-front");
            if (frontAudios.length > 0) {
                frontAudios[0].play().catch(function () {});
            }
        }
    }

    document.addEventListener("DOMContentLoaded", function () {
        setupClipboardImagePaste("card-front-text", "front");
        setupClipboardImagePaste("card-back-text", "back");
        initStudyStageHooks();
    });

    document.body.addEventListener("htmx:afterSwap", function (ev) {
        if (ev.detail && ev.detail.target && ev.detail.target.id === "flashcard-study-container") {
            initStudyStageHooks();
        }
    });

    document.addEventListener("keydown", function (ev) {
        const stage = document.getElementById("active-flashcard-stage");
        if (!stage) return;
        const activeTag = document.activeElement ? document.activeElement.tagName : "";
        if (["INPUT", "TEXTAREA", "SELECT"].includes(activeTag)) return;

        if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "z") {
            const undoBtn = document.getElementById("btn-undo-review");
            if (undoBtn && !undoBtn.disabled) {
                ev.preventDefault();
                undoBtn.click();
            }
            return;
        }

        const revealBox = document.getElementById("flashcard-reveal-box");
        const isFrontOnly = revealBox && !revealBox.classList.contains("hidden");
        if ((ev.code === "Space" || ev.key === "Enter") && isFrontOnly) {
            ev.preventDefault();
            window.revealFlashcardAnswer();
            return;
        }
        if (["1", "2", "3", "4"].includes(ev.key) && !isFrontOnly) {
            const btn = document.querySelector('#flashcard-rating-bar button[data-rating-key="' + ev.key + '"]');
            if (btn) {
                ev.preventDefault();
                btn.click();
            }
            return;
        }
        if (ev.key.toLowerCase() === "r") {
            ev.preventDefault();
            window.replayFlashcardAudio();
        } else if (ev.key.toLowerCase() === "e") {
            ev.preventDefault();
            window.openQuickEditModal();
        } else if (ev.key === "@") {
            const susp = document.getElementById("btn-suspend-card");
            if (susp) {
                ev.preventDefault();
                susp.click();
            }
        }
    });
})();
