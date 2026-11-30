const statusEl = document.getElementById("ollama-status");
const dropZone = document.getElementById("drop-zone");
const fileInput = document.getElementById("file-input");
const uploadFeedback = document.getElementById("upload-feedback");
const docTotals = document.getElementById("doc-totals");
const scopeBar = document.getElementById("scope-bar");
const scopeRadios = document.querySelectorAll('input[name="doc-scope"]');
const contextWarning = document.getElementById("context-warning");
const docListEl = document.getElementById("doc-list");
const btnClearChat = document.getElementById("btn-clear-chat");
const chatArea = document.getElementById("chat-area");
const chatEmpty = document.getElementById("chat-empty");
const suggestionsBox = document.getElementById("suggestions-box");
const suggestionsList = document.getElementById("suggestions-list");
const askForm = document.getElementById("ask-form");
const questionInput = document.getElementById("question-input");
const btnAsk = document.getElementById("btn-ask");
const answerMode = document.getElementById("answer-mode");

let documents = [];
let selectedDocIds = new Set();
let scopeMode = "all";
let history = [];
let isBusy = false;

async function checkOllamaStatus() {
    try {
        const res = await fetch("/api/status");
        const data = await res.json();
        const ready = data.connected && data.model_available;
        if (ready) {
            const caps = [data.model];
            if (data.tesseract_available) caps.push("OCR");
            if (data.vision_supported) caps.push("Vision");
            statusEl.textContent = `Ready · ${caps.join(" · ")}`;
        } else {
            statusEl.textContent = data.message;
        }
        statusEl.className = "status-pill " + (ready ? "status-ok" : "status-error");
    } catch {
        statusEl.textContent = "Server offline";
        statusEl.className = "status-pill status-error";
    }
}

function getActiveDocIds() {
    if (scopeMode === "all") {
        return documents.map((d) => d.doc_id);
    }
    return documents.filter((d) => selectedDocIds.has(d.doc_id)).map((d) => d.doc_id);
}

function getActiveCharCount() {
    const activeSet = new Set(getActiveDocIds());
    return documents
        .filter((d) => activeSet.has(d.doc_id))
        .reduce((sum, d) => sum + d.char_count, 0);
}

function updateContextAndControls() {
    const activeIds = getActiveDocIds();
    const activeChars = getActiveCharCount();
    const overLimit = activeChars > window.MAX_DOC_CHARS;

    if (documents.length > 0 && overLimit) {
        contextWarning.textContent =
            `Large selection (${activeChars.toLocaleString()} chars) — relevant pages auto-selected per question.`;
        contextWarning.classList.remove("d-none");
    } else {
        contextWarning.classList.add("d-none");
    }

    const canQuery = activeIds.length > 0 && !isBusy;
    questionInput.disabled = !canQuery;
    btnAsk.disabled = !canQuery;
    btnClearChat.disabled = history.length === 0 || isBusy;
}

function clearChatUI() {
    history = [];
    chatArea.querySelectorAll(".msg-row").forEach((el) => el.remove());
    if (documents.length > 0) {
        chatEmpty.classList.add("d-none");
        suggestionsBox.classList.remove("d-none");
    } else {
        chatEmpty.classList.remove("d-none");
        suggestionsBox.classList.add("d-none");
    }
    updateContextAndControls();
}

function renderDocumentList() {
    const totalWords = documents.reduce((s, d) => s + d.word_count, 0);
    docTotals.textContent = documents.length
        ? `${documents.length} file${documents.length === 1 ? "" : "s"} · ${totalWords.toLocaleString()} words`
        : "0 files";

    scopeBar.classList.toggle("d-none", documents.length === 0);
    docListEl.innerHTML = "";

    if (documents.length === 0) {
        const empty = document.createElement("div");
        empty.className = "text-secondary small p-3 text-center";
        empty.textContent = "No files uploaded";
        docListEl.appendChild(empty);
        updateContextAndControls();
        return;
    }

    documents.forEach((doc) => {
        const row = document.createElement("div");
        row.className = "doc-item";

        const left = document.createElement("div");
        left.className = "d-flex align-items-center gap-2 min-w-0";

        if (scopeMode === "selected") {
            const cb = document.createElement("input");
            cb.type = "checkbox";
            cb.className = "form-check-input mt-0";
            cb.checked = selectedDocIds.has(doc.doc_id);
            cb.addEventListener("change", () => {
                if (cb.checked) {
                    selectedDocIds.add(doc.doc_id);
                } else {
                    selectedDocIds.delete(doc.doc_id);
                }
                clearChatUI();
                updateContextAndControls();
            });
            left.appendChild(cb);
        }

        const info = document.createElement("div");
        info.className = "min-w-0";

        const nameEl = document.createElement("div");
        nameEl.className = "small fw-medium text-truncate";
        nameEl.style.maxWidth = "250px";
        nameEl.title = doc.filename;
        nameEl.textContent = doc.filename;

        const parts = [doc.file_type, doc.file_size];
        if (doc.page_count) parts.push(`${doc.page_count}p`);
        parts.push(doc.extraction_method || "Direct Text");
        if (doc.ocr_confidence != null) parts.push(`OCR ${doc.ocr_confidence}%`);

        const metaEl = document.createElement("div");
        metaEl.className = "doc-meta";
        metaEl.textContent = parts.join(" · ");

        info.appendChild(nameEl);
        info.appendChild(metaEl);

        if (doc.warnings && doc.warnings.length > 0) {
            const warnEl = document.createElement("div");
            warnEl.className = "text-warning-emphasis small mt-1";
            warnEl.textContent = doc.warnings.join(" ");
            info.appendChild(warnEl);
        }

        left.appendChild(info);

        const btnRem = document.createElement("button");
        btnRem.type = "button";
        btnRem.className = "btn btn-outline-danger btn-sm py-0 px-2 flex-shrink-0";
        btnRem.textContent = "Remove";
        btnRem.addEventListener("click", () => removeDocument(doc.doc_id));

        row.appendChild(left);
        row.appendChild(btnRem);
        docListEl.appendChild(row);
    });

    updateContextAndControls();
}

async function removeDocument(docId) {
    try {
        const res = await fetch(`/api/documents/${docId}`, { method: "DELETE" });
        const data = await res.json();
        if (!res.ok) return;

        documents = data.documents || [];
        selectedDocIds.delete(docId);
        clearChatUI();
        renderDocumentList();
    } catch {
        // Ignore transient error
    }
}

function showUploadFeedback(data) {
    const messages = [];
    if (data.added && data.added.length > 0) {
        messages.push(`Added ${data.added.length} file(s).`);
    }
    if (data.skipped && data.skipped.length > 0) {
        const names = data.skipped.map((s) => s.filename).join(", ");
        messages.push(`Duplicate skipped: ${names}.`);
    }
    if (data.errors && data.errors.length > 0) {
        const errs = data.errors.map((e) => `${e.filename}: ${e.error}`).join(" | ");
        messages.push(errs);
    }

    if (messages.length === 0) {
        uploadFeedback.classList.add("d-none");
        return;
    }

    const hasError = data.errors && data.errors.length > 0;
    uploadFeedback.className = `alert py-2 px-3 small mb-2 ${hasError ? "alert-warning" : "alert-success"}`;
    uploadFeedback.textContent = messages.join(" ");
    uploadFeedback.classList.remove("d-none");
}

async function handleFilesUpload(fileList) {
    if (!fileList || fileList.length === 0) return;
    uploadFeedback.className = "alert alert-info py-2 px-3 small mb-2";
    uploadFeedback.textContent = `Processing ${fileList.length} file(s)...`;
    uploadFeedback.classList.remove("d-none");

    isBusy = true;
    updateContextAndControls();

    const formData = new FormData();
    Array.from(fileList).forEach((file) => formData.append("files", file));

    try {
        const res = await fetch("/api/upload", { method: "POST", body: formData });
        const data = await res.json();

        if (!res.ok && !data.documents) {
            uploadFeedback.className = "alert alert-danger py-2 px-3 small mb-2";
            uploadFeedback.textContent = data.error || "Upload failed.";
            uploadFeedback.classList.remove("d-none");
            return;
        }

        documents = data.documents || [];
        (data.added || []).forEach((d) => selectedDocIds.add(d.doc_id));
        showUploadFeedback(data);

        suggestionsList.innerHTML = "";
        (data.suggestions || []).forEach((q) => {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "suggest-btn";
            btn.textContent = q;
            btn.addEventListener("click", () => submitQuestion(q));
            suggestionsList.appendChild(btn);
        });

        clearChatUI();
        renderDocumentList();
        fileInput.value = "";
    } catch {
        uploadFeedback.className = "alert alert-danger py-2 px-3 small mb-2";
        uploadFeedback.textContent = "Could not connect to the Flask server.";
        uploadFeedback.classList.remove("d-none");
    } finally {
        isBusy = false;
        updateContextAndControls();
    }
}

function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
}

function formatInline(safeText) {
    return safeText
        .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
        .replace(/\*([^*]+)\*/g, "<em>$1</em>")
        .replace(/`([^`]+)`/g, "<code>$1</code>")
        .replace(/\$\\approx\$/g, "≈")
        .replace(/\$\\rightarrow\$/g, "→")
        .replace(/\$([^$\n]{1,45})\$/g, "$1");
}

function formatAnswerHtml(rawText) {
    const lines = escapeHtml(rawText || "").split(/\r?\n/);
    const out = [];
    let inList = false;

    for (const rawLine of lines) {
        const line = rawLine.trim();
        if (!line) {
            if (inList) {
                out.push("</ul>");
                inList = false;
            }
            continue;
        }

        const headingMatch = line.match(/^#{1,4}\s+(.+)$/);
        const boldHeadingMatch = line.match(/^\*\*(\d+\..+?)\*\*$/);
        const bulletMatch = line.match(/^[-*•]\s+(.+)$/);

        if (headingMatch || boldHeadingMatch) {
            if (inList) {
                out.push("</ul>");
                inList = false;
            }
            const title = headingMatch ? headingMatch[1] : boldHeadingMatch[1];
            out.push(`<div class="ans-h">${formatInline(title)}</div>`);
        } else if (bulletMatch) {
            if (!inList) {
                out.push("<ul>");
                inList = true;
            }
            out.push(`<li>${formatInline(bulletMatch[1])}</li>`);
        } else {
            if (inList) {
                out.push("</ul>");
                inList = false;
            }
            out.push(`<p>${formatInline(line)}</p>`);
        }
    }

    if (inList) out.push("</ul>");
    return out.join("");
}

function appendBubble(role, text, isError = false) {
    chatEmpty.classList.add("d-none");
    suggestionsBox.classList.add("d-none");

    const row = document.createElement("div");
    row.className = `msg-row ${role}`;

    const bubble = document.createElement("div");
    bubble.className = `bubble ${role}${isError ? " error" : ""}`;
    bubble.textContent = text;

    row.appendChild(bubble);
    chatArea.appendChild(row);
    chatArea.scrollTop = chatArea.scrollHeight;
    return bubble;
}

async function submitQuestion(questionText) {
    const q = questionText.trim();
    const activeIds = getActiveDocIds();
    if (!q || activeIds.length === 0 || isBusy) return;

    isBusy = true;
    updateContextAndControls();
    appendBubble("user", q);
    const loadingBubble = appendBubble("assistant", "Thinking...");

    try {
        const res = await fetch("/api/ask", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                doc_ids: activeIds,
                question: q,
                history,
                mode: answerMode.value,
            }),
        });
        const data = await res.json();

        if (!res.ok) {
            loadingBubble.className = "bubble assistant error";
            loadingBubble.textContent = data.error || "Failed to generate answer.";
            return;
        }

        loadingBubble.innerHTML = formatAnswerHtml(data.answer);
        if (data.sources && data.sources.length > 0) {
            const srcEl = document.createElement("div");
            srcEl.className = "source-line";
            srcEl.textContent = `Sources: ${data.sources.join(", ")}`;
            loadingBubble.appendChild(srcEl);
        }
        history.push({ role: "user", content: q });
        history.push({ role: "assistant", content: data.answer });
    } catch {
        loadingBubble.className = "bubble assistant error";
        loadingBubble.textContent = "Request failed. Check if the server and Ollama are running.";
    } finally {
        isBusy = false;
        updateContextAndControls();
        chatArea.scrollTop = chatArea.scrollHeight;
        questionInput.focus();
    }
}

fileInput.addEventListener("change", (e) => {
    if (e.target.files.length > 0) {
        handleFilesUpload(e.target.files);
    }
});

dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropZone.classList.add("drag-over");
});

dropZone.addEventListener("dragleave", () => {
    dropZone.classList.remove("drag-over");
});

dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropZone.classList.remove("drag-over");
    if (e.dataTransfer.files.length > 0) {
        handleFilesUpload(e.dataTransfer.files);
    }
});

scopeRadios.forEach((radio) => {
    radio.addEventListener("change", (e) => {
        scopeMode = e.target.value;
        clearChatUI();
        renderDocumentList();
    });
});

btnClearChat.addEventListener("click", clearChatUI);

askForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const val = questionInput.value;
    questionInput.value = "";
    submitQuestion(val);
});

checkOllamaStatus();
