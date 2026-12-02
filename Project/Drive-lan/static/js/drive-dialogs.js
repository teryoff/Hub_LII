export function createDriveDialogs(dialog) {
    const form = dialog.querySelector("form");
    const title = dialog.querySelector("[data-dialog-title]");
    const message = dialog.querySelector("[data-dialog-message]");
    const field = dialog.querySelector("[data-dialog-field]");
    const label = dialog.querySelector("label");
    const input = dialog.querySelector("input");
    const error = dialog.querySelector("[data-dialog-error]");
    const close = dialog.querySelector("[data-dialog-close]");
    const accept = dialog.querySelector("[value=accept]");
    let queue = Promise.resolve();
    let pending = null;
    let options = null;
    let result = null;

    function clearError() {
        error.hidden = true;
        error.textContent = "";
        input.removeAttribute("aria-invalid");
    }

    form.addEventListener("submit", (event) => {
        event.preventDefault();
        if (options.mode === "prompt" && !input.value.trim()) {
            ProjectNotice.report(error,"Введите название.");
            error.hidden = false;
            input.setAttribute("aria-invalid", "true");
            input.focus();
            return;
        }
        result = options.mode === "prompt" ? input.value : true;
        dialog.close();
    });
    input.addEventListener("input", clearError);
    close.addEventListener("click", () => dialog.close());
    dialog.addEventListener("cancel", (event) => {
        event.preventDefault();
        dialog.close();
    });
    dialog.addEventListener("close", () => {
        const resolve = pending;
        const value = result;
        pending = null;
        options = null;
        result = null;
        input.value = "";
        clearError();
        resolve?.(value);
    });

    // Подтверждения ставим в очередь, чтобы новое действие не заменило открытый вопрос.
    function show(mode, settings) {
        const response = queue.then(() => new Promise((resolve, reject) => {
            options = { ...settings, mode };
            result = null;
            pending = resolve;
            title.textContent = settings.title;
            message.textContent = settings.message || "";
            message.hidden = !settings.message;
            field.hidden = mode !== "prompt";
            input.disabled = mode !== "prompt";
            input.type = "text";
            input.value = settings.value || "";
            label.textContent = settings.label || "НАЗВАНИЕ";
            accept.textContent = settings.acceptLabel || "СОХРАНИТЬ";
            accept.classList.toggle("ui-button-danger", Boolean(settings.danger));
            clearError();
            try {
                dialog.showModal();
                const focusTarget = mode === "prompt" ? input : close;
                focusTarget.focus();
                if (mode === "prompt" && input.type === "text") {
                    input.select();
                }
            } catch (error) {
                pending = null;
                reject(error);
            }
        }));
        queue = response.catch(() => {});
        return response;
    }

    return {
        confirm: (settings) => show("confirm", settings).then(Boolean),
        prompt: (settings) => show("prompt", settings),
    };
}
