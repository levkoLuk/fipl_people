(function () {
    "use strict";

    const form = document.querySelector("form[data-ai-suggest-url]");
    if (!form) {
        return;
    }

    const suggestUrl = form.dataset.aiSuggestUrl;
    const toggle = form.querySelector('input[name="ai_enabled"]');
    const isBulk = form.id === "bulk-material-form" || Boolean(form.querySelector(".bulk-row"));

    const ALLOWED_SUFFIX = /\.(pdf|docx|pptx|txt|md|rtf|odt|png|jpe?g|tiff?)$/i;
    const MAX_FILES = 10;
    const MAX_BYTES = Number(form.dataset.aiMaxBytes) || 400 * 1024 * 1024;
    const UNDO_TIMEOUT_MS = 12000;

    const ui = new WeakMap();
    const jobs = new WeakMap();
    const groups = new Set();
    const pending = [];
    let running = false;
    let counter = 0;

    const toggleOn = () => !toggle || toggle.checked;

    function field(group, name) {
        if (!group) {
            return null;
        }
        if (isBulk) {
            return group.querySelector(`[name$="-${name}"]`) || form.querySelector(`[name="${name}"]`);
        }
        return form.querySelector(`[name="${name}"]`);
    }

    function hostFor(group) {
        const content = field(group, "content");
        if (content) {
            return content.closest(".field") || content;
        }
        return group;
    }

    function stateOf(group) {
        let state = ui.get(group);
        if (!state) {
            state = { status: null, box: null, undo: null };
            ui.set(group, state);
        }
        return state;
    }

    function removeNode(node) {
        if (node && node.parentNode) {
            node.parentNode.removeChild(node);
        }
    }

    function clearStatus(group) {
        const state = stateOf(group);
        removeNode(state.status);
        state.status = null;
    }

    function clearBox(group) {
        const state = stateOf(group);
        removeNode(state.box);
        state.box = null;
    }

    function clearUndo(group) {
        const state = stateOf(group);
        removeNode(state.undo);
        state.undo = null;
    }

    function clearGroup(group) {
        clearStatus(group);
        clearBox(group);
        clearUndo(group);
    }

    function place(group, node) {
        const host = hostFor(group);
        if (host === group) {
            group.appendChild(node);
        } else {
            host.insertAdjacentElement("afterend", node);
        }
        return node;
    }

    function renderStatus(group, text, spinning) {
        clearBox(group);
        clearStatus(group);
        const element = document.createElement("div");
        element.className = "ai-status";
        element.setAttribute("role", "status");
        element.setAttribute("aria-live", "polite");
        if (spinning) {
            const spinner = document.createElement("span");
            spinner.className = "ai-spinner";
            spinner.setAttribute("aria-hidden", "true");
            element.appendChild(spinner);
            element.appendChild(document.createTextNode(" "));
        }
        element.appendChild(document.createTextNode(text));
        stateOf(group).status = place(group, element);
    }

    function clearProposalAndStatus(group) {
        clearStatus(group);
        clearBox(group);
    }

    function applyDescription(group, description) {
        const content = field(group, "content");
        if (!content) {
            return;
        }
        const previous = content.value;
        content.value = description;
        content.dispatchEvent(new Event("input", { bubbles: true }));
        clearGroup(group);

        const toast = document.createElement("div");
        toast.className = "ai-undo";
        toast.setAttribute("role", "status");
        toast.setAttribute("aria-live", "polite");
        const label = document.createElement("span");
        label.textContent = "Описание вставлено.";
        const undo = document.createElement("button");
        undo.type = "button";
        undo.className = "button button-small button-secondary";
        undo.textContent = "Отменить вставку";
        undo.addEventListener("click", () => {
            if (content.value === description) {
                content.value = previous;
                content.dispatchEvent(new Event("input", { bubbles: true }));
            }
            clearUndo(group);
        });
        toast.append(label, undo);
        toast.dataset.undoId = String(++counter);
        stateOf(group).undo = place(group, toast);

        window.setTimeout(() => {
            if (stateOf(group).undo === toast) {
                clearUndo(group);
            }
        }, UNDO_TIMEOUT_MS);
    }

    function renderProposal(group, description) {
        clearGroup(group);
        const box = document.createElement("div");
        box.className = "ai-proposal";
        const label = document.createElement("p");
        label.className = "ai-proposal-label";
        label.textContent = "Предложенное описание";
        const text = document.createElement("p");
        text.className = "ai-proposal-text";
        text.textContent = description;
        const actions = document.createElement("div");
        actions.className = "ai-proposal-actions";

        const apply = document.createElement("button");
        apply.type = "button";
        apply.className = "button button-small button-primary";
        apply.textContent = "Использовать";
        apply.addEventListener("click", () => applyDescription(group, description));

        const close = document.createElement("button");
        close.type = "button";
        close.className = "button button-small button-secondary";
        close.textContent = "Закрыть";
        close.addEventListener("click", () => clearBox(group));

        actions.append(apply, close);
        box.append(label, text, actions);
        stateOf(group).box = place(group, box);
    }

    function renderError(group, message, retryable) {
        clearProposalAndStatus(group);
        const box = document.createElement("div");
        box.className = "ai-error";
        box.setAttribute("role", "alert");
        const text = document.createElement("p");
        text.textContent = message;
        const actions = document.createElement("div");
        actions.className = "ai-proposal-actions";

        if (retryable !== false) {
            const retry = document.createElement("button");
            retry.type = "button";
            retry.className = "button button-small button-secondary";
            retry.textContent = "Повторить";
            retry.addEventListener("click", () => {
                const input = group.querySelector('input[type="file"]');
                const files = input ? Array.from(input.files || []) : [];
                if (!files.length) {
                    return;
                }
                clearBox(group);
                enqueue(group, files);
            });
            actions.appendChild(retry);
        }

        const close = document.createElement("button");
        close.type = "button";
        close.className = "button button-small button-secondary";
        close.textContent = "Закрыть";
        close.addEventListener("click", () => clearBox(group));
        actions.appendChild(close);

        box.append(text, actions);
        stateOf(group).box = place(group, box);
    }

    function validateFiles(files) {
        if (files.length > MAX_FILES) {
            return `Можно отправить не более ${MAX_FILES} файлов одновременно.`;
        }
        const unsupported = files.find((file) => !ALLOWED_SUFFIX.test(file.name));
        if (unsupported) {
            return `Файл «${unsupported.name}» не поддерживается. ` +
                "Допустимы PDF, DOCX, PPTX, TXT, MD, RTF, ODT, PNG, JPG, TIFF.";
        }
        const oversized = files.find((file) => file.size > MAX_BYTES);
        if (oversized) {
            const limitMb = Math.round(MAX_BYTES / (1024 * 1024));
            return `Файл «${oversized.name}» превышает ${limitMb} МБ.`;
        }
        return "";
    }

    function maybeAutofillTitle(group, files) {
        const title = field(group, "title");
        if (!title || !files.length) {
            return;
        }
        if (title.value.trim() && title.dataset.aiAutoFilled !== "1") {
            return;
        }
        const stem = (files[0].name || "").replace(/\.[^.]+$/, "");
        if (!stem) {
            return;
        }
        title.value = stem;
        title.dataset.aiAutoFilled = "1";
    }

    function materialTypeFor(group) {
        const select = field(group, "material_type");
        if (select && select.value) {
            return select.value;
        }
        const globalSelect = form.querySelector('select[name="material_type"]');
        return globalSelect ? globalSelect.value : "";
    }

    function defaultErrorMessage(status) {
        if (status === 403) {
            return "Нет доступа к AI-подсказкам. Обновите страницу и войдите снова.";
        }
        if (status === 413) {
            return "Файлы слишком большие для AI-подсказки.";
        }
        if (status === 415) {
            return "Один из файлов не поддерживается.";
        }
        if (status === 422) {
            return "В файлах не удалось найти текст. Введите описание вручную.";
        }
        if (status === 503) {
            return "AI-подсказки отключены.";
        }
        if (status === 504) {
            return "Сервис описаний не ответил вовремя. Попробуйте позже.";
        }
        return "Не удалось получить описание. Попробуйте позже.";
    }

    async function requestSuggestion(job) {
        const body = new FormData();
        job.files.forEach((file) => body.append("files", file, file.name));
        const title = field(job.group, "title");
        body.append("title", title ? title.value : "");
        body.append("material_type", materialTypeFor(job.group));
        body.append("ai_enabled", "1");

        const token = form.querySelector('input[name="csrfmiddlewaretoken"]');
        const response = await fetch(suggestUrl, {
            method: "POST",
            body,
            headers: { "X-CSRFToken": token ? token.value : "" },
            credentials: "same-origin",
            signal: job.controller.signal,
        });

        let payload = null;
        try {
            payload = await response.json();
        } catch (error) {
            payload = null;
        }

        if (!response.ok) {
            const message = payload && payload.error && payload.error.message
                ? payload.error.message
                : defaultErrorMessage(response.status);
            throw suggestionError(message);
        }
        if (!payload || typeof payload.description !== "string" || !payload.description.trim()) {
            throw suggestionError("Сервис вернул пустое описание. Попробуйте позже.");
        }
        return payload.description.trim();
    }

    function suggestionError(message) {
        const error = new Error(message);
        error.name = "AiSuggestionError";
        return error;
    }

    function cancelJob(group) {
        const job = jobs.get(group);
        if (job) {
            job.cancelled = true;
            job.controller.abort();
            jobs.delete(group);
        }
        for (let index = pending.length - 1; index >= 0; index -= 1) {
            if (pending[index].group === group) {
                pending.splice(index, 1);
            }
        }
    }

    function enqueue(group, files) {
        groups.add(group);
        cancelJob(group);
        clearGroup(group);
        const job = {
            id: ++counter,
            group,
            files,
            controller: new AbortController(),
            cancelled: false,
        };
        jobs.set(group, job);
        pending.push(job);
        renderStatus(group, "В очереди", false);
        processQueue();
    }

    async function processQueue() {
        if (running) {
            return;
        }
        running = true;
        try {
            while (pending.length) {
                if (!toggleOn()) {
                    pending.length = 0;
                    break;
                }
                const job = pending.shift();
                if (job.cancelled || jobs.get(job.group) !== job) {
                    continue;
                }
                renderStatus(job.group, "Анализ файла...", true);
                try {
                    const description = await requestSuggestion(job);
                    if (!job.cancelled && jobs.get(job.group) === job) {
                        renderProposal(job.group, description);
                    }
                } catch (error) {
                    if (job.cancelled || (error && error.name === "AbortError")) {
                        continue;
                    }
                    if (jobs.get(job.group) === job) {
                        const message = error && error.name === "AiSuggestionError" && error.message
                            ? error.message
                            : defaultErrorMessage(0);
                        renderError(job.group, message, true);
                    }
                }
            }
        } finally {
            running = false;
        }
    }

    function cancelEverything() {
        groups.forEach((group) => cancelJob(group));
        pending.length = 0;
        groups.forEach((group) => clearGroup(group));
        form.querySelectorAll(".ai-status, .ai-proposal, .ai-error, .ai-undo").forEach((node) => node.remove());
    }

    form.addEventListener("change", (event) => {
        const target = event.target;
        if (!(target instanceof HTMLInputElement) || target.type !== "file") {
            return;
        }
        const group = isBulk ? target.closest(".bulk-row") : form;
        if (!group) {
            return;
        }
        groups.add(group);
        const files = Array.from(target.files || []);
        cancelJob(group);
        clearGroup(group);
        if (!toggleOn() || !files.length) {
            return;
        }
        maybeAutofillTitle(group, files);
        const problem = validateFiles(files);
        if (problem) {
            renderError(group, problem, false);
            return;
        }
        enqueue(group, files);
    });

    form.addEventListener("input", (event) => {
        if (event.target.matches('input[name$="-title"], input[name="title"]')) {
            delete event.target.dataset.aiAutoFilled;
        }
    });

    if (toggle) {
        toggle.addEventListener("change", () => {
            if (!toggle.checked) {
                cancelEverything();
            }
        });
    }

    window.addEventListener("pagehide", cancelEverything);
})();
