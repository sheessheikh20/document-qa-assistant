const statusEl = document.getElementById("ollama-status");
const fileInput = document.getElementById("file-input");
const uploadFeedback = document.getElementById("upload-feedback");
const docTotals = document.getElementById("doc-totals");
const scopeBar = document.getElementById("scope-bar");
const scopeRadios = document.querySelectorAll('input[name="doc-scope"]');
const contextWarning = document.getElementById("context-warning");
const docListEl = document.getElementById("doc-list");
const previewSection = document.getElementById("preview-section");
const previewTitle = document.getElementById("preview-title");
const docPreview = document.getElementById("doc-preview");
const btnSummarize = document.getElementById("btn-summarize");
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
let activePreviewId = null;

async function checkOllamaStatus() {
    try {
        const res = await fetch("/api/status");
        const data = await res.json();
        const extras = [];
        if (data.tesseract_available) extras.push("OCR ready");
        if (data.vision_supported) extras.push("Vision ready");
        const suffix = extras.length ? ` · ${extras.join(" · ")}` : "";
        statusEl.textContent = `${data.message}${suffix}`;
        statusEl.className = "status-pill " + (data.connected && data.model_available ? "status-ok" : "status-error");
    } catch {
        statusEl.textContent = "Server unreachable";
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
            `Selected documents total ${activeChars.toLocaleString()} characters (over ${window.MAX_DOC_CHARS.toLocaleString()}). ` +
            `Relevant pages will be selected automatically for each question.`;
        contextWarning.classList.remove("d-none");
    } else {
        contextWarning.classList.add("d-none");
    }

    const canQuery = activeIds.length > 0 && !isBusy;
    questionInput.disabled = !canQuery;
    btnAsk.disabled = !canQuery;
    btnSummarize.disabled = !canQuery;
    btnClearChat.disabled = documents.length === 0 || isBusy;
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
}

function renderDocumentList() {
    const totalWords = documents.reduce((s, d) => s + d.word_count, 0);
    docTotals.textContent = `${documents.length} file${documents.length === 1 ? "" : "s"} · ${totalWords.toLocaleString()} words`;

    scopeBar.classList.toggle("d-none", documents.length === 0);
    docListEl.innerHTML = "";

    if (documents.length === 0) {
        const empty = document.createElement("div");
        empty.className = "text-secondary small p-2";
        empty.textContent = "No documents uploaded yet.";
        docListEl.appendChild(empty);
        previewSection.classList.add("d-none");
        activePreviewId = null;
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
        nameEl.style.maxWidth = "260px";
        nameEl.title = doc.filename;
        nameEl.textContent = doc.filename;

        const pagesText = doc.page_count ? `${doc.page_count}p · ` : "";
        const confText = doc.ocr_confidence != null ? ` · OCR ${doc.ocr_confidence}%` : "";
        const metaEl = document.createElement("div");
        metaEl.className = "doc-meta";
        metaEl.textContent =
            `${doc.file_type} · ${doc.file_size} · ${pagesText}${doc.word_count} words · ` +
            `${doc.extraction_method || "Direct Text"}${confText} · ${doc.status}`;

        const detailEl = document.createElement("div");
        detailEl.className = "doc-meta";
        detailEl.textContent =
            `Direct: ${doc.direct_status || "N/A"} | OCR: ${doc.ocr_status || "N/A"} | Vision: ${doc.vision_status || "N/A"}`;

        info.appendChild(nameEl);
        info.appendChild(metaEl);
        info.appendChild(detailEl);

        if (doc.warnings && doc.warnings.length > 0) {
            const warnEl = document.createElement("div");
            warnEl.className = "text-warning-emphasis small mt-1";
            warnEl.textContent = doc.warnings.join(" ");
            info.appendChild(warnEl);
        }
        left.appendChild(info);

        const actions = document.createElement("div");
        actions.className = "d-flex gap-1 flex-shrink-0";

        const btnPrev = document.createElement("button");
        btnPrev.type = "button";
        btnPrev.className = "btn btn-outline-secondary btn-sm py-0 px-2";
        btnPrev.textContent = "Preview";
        btnPrev.addEventListener("click", () => loadPreview(doc.doc_id));

        const btnRem = document.createElement("button");
        btnRem.type = "button";
        btnRem.className = "btn btn-outline-danger btn-sm py-0 px-2";
        btnRem.textContent = "Remove";
        btnRem.addEventListener("click", () => removeDocument(doc.doc_id));

        actions.appendChild(btnPrev);
        actions.appendChild(btnRem);

        row.appendChild(left);
        row.appendChild(actions);
        docListEl.appendChild(row);
    });

    updateContextAndControls();
}

async function loadPreview(docId) {
    try {
        const res = await fetch(`/api/documents/${docId}/preview`);
        const data = await res.json();
        if (!res.ok) return;
        activePreviewId = docId;
        previewTitle.textContent = `Preview: ${data.filename}`;
        docPreview.textContent = data.text;
        previewSection.classList.remove("d-none");
    } catch {
        // Ignore transient preview errors
    }
}

async function removeDocument(docId) {
    try {
        const res = await fetch(`/api/documents/${docId}`, { method: "DELETE" });
        const data = await res.json();
        if (!res.ok) return;

        documents = data.documents || [];
        selectedDocIds.delete(docId);
        if (activePreviewId === docId) {
            if (documents.length > 0) {
                loadPreview(documents[0].doc_id);
            } else {
                previewSection.classList.add("d-none");
                activePreviewId = null;
            }
        }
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
        const names = data.skipped.map((s) => `${s.filename} (${s.reason})`).join(", ");
        messages.push(`Skipped duplicate: ${names}.`);
    }
    if (data.errors && data.errors.length > 0) {
        const errs = data.errors.map((e) => `${e.filename}: ${e.error}`).join(" | ");
        messages.push(`Failed: ${errs}`);
    }

    if (messages.length === 0) {
        uploadFeedback.classList.add("d-none");
        return;
    }

    const hasError = data.errors && data.errors.length > 0;
    uploadFeedback.className = `alert py-2 px-3 small mt-1 mb-2 ${hasError ? "alert-warning" : "alert-success"}`;
    uploadFeedback.textContent = messages.join(" ");
    uploadFeedback.classList.remove("d-none");
}

async function handleFilesUpload(fileList) {
    if (!fileList || fileList.length === 0) return;
    uploadFeedback.className = "alert alert-info py-2 px-3 small mt-1 mb-2";
    uploadFeedback.textContent = `Processing ${fileList.length} file(s) and running OCR if needed...`;
    uploadFeedback.classList.remove("d-none");

    isBusy = true;
    updateContextAndControls();

    const formData = new FormData();
    Array.from(fileList).forEach((file) => formData.append("files", file));

    try {
        const res = await fetch("/api/upload", { method: "POST", body: formData });
        const data = await res.json();

        if (!res.ok && !data.documents) {
            uploadFeedback.className = "alert alert-danger py-2 px-3 small mt-1 mb-2";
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

        if (!activePreviewId && documents.length > 0) {
            loadPreview(documents[0].doc_id);
        } else if (data.added && data.added.length > 0) {
            loadPreview(data.added[0].doc_id);
        }

        clearChatUI();
        renderDocumentList();
        fileInput.value = "";
    } catch {
        uploadFeedback.className = "alert alert-danger py-2 px-3 small mt-1 mb-2";
        uploadFeedback.textContent = "Could not connect to the Flask server.";
        uploadFeedback.classList.remove("d-none");
    } finally {
        isBusy = false;
        updateContextAndControls();
    }
}

function appendBubble(role, text, sources = null, isError = false) {
    chatEmpty.classList.add("d-none");
    suggestionsBox.classList.add("d-none");

    const row = document.createElement("div");
    row.className = `msg-row ${role}`;

    const bubble = document.createElement("div");
    bubble.className = `bubble ${role}${isError ? " error" : ""}`;
    bubble.textContent = text;

    if (sources && sources.length > 0) {
        const srcEl = document.createElement("div");
        srcEl.className = "source-line";
        srcEl.textContent = `Context used: ${sources.join(", ")}`;
        bubble.appendChild(srcEl);
    }

    row.appendChild(bubble);
    chatArea.appendChild(row);
    chatArea.scrollTop = chatArea.scrollHeight;
    return bubble;
}

async function runDocRequest(endpoint, bodyPayload, userLabel, loadingText, fallbackError) {
    isBusy = true;
    updateContextAndControls();
    appendBubble("user", userLabel);
    const loadingBubble = appendBubble("assistant", loadingText);

    try {
        const res = await fetch(endpoint, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(bodyPayload),
        });
        const data = await res.json();

        if (!res.ok) {
            loadingBubble.className = "bubble assistant error";
            loadingBubble.textContent = data.error || fallbackError;
            return;
        }

        loadingBubble.textContent = data.answer;
        if (data.sources && data.sources.length > 0) {
            const srcEl = document.createElement("div");
            srcEl.className = "source-line";
            srcEl.textContent = `Context used: ${data.sources.join(", ")}`;
            loadingBubble.appendChild(srcEl);
        }
        history.push({ role: "user", content: userLabel });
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

async function submitQuestion(questionText) {
    const q = questionText.trim();
    const activeIds = getActiveDocIds();
    if (!q || activeIds.length === 0 || isBusy) return;

    await runDocRequest(
        "/api/ask",
        {
            doc_ids: activeIds,
            question: q,
            history,
            mode: answerMode.value,
        },
        q,
        "Generating answer...",
        "Failed to generate answer."
    );
}

async function handleSummarize() {
    const activeIds = getActiveDocIds();
    if (activeIds.length === 0 || isBusy) return;

    await runDocRequest(
        "/api/summarize",
        { doc_ids: activeIds, mode: answerMode.value },
        "Summarize the selected document(s).",
        "Summarizing...",
        "Failed to summarize."
    );
}

fileInput.addEventListener("change", (e) => {
    if (e.target.files.length > 0) {
        handleFilesUpload(e.target.files);
    }
});

scopeRadios.forEach((radio) => {
    radio.addEventListener("change", (e) => {
        scopeMode = e.target.value;
        clearChatUI();
        renderDocumentList();
    });
});

btnSummarize.addEventListener("click", handleSummarize);
btnClearChat.addEventListener("click", clearChatUI);

askForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const val = questionInput.value;
    questionInput.value = "";
    submitQuestion(val);
});

checkOllamaStatus();
