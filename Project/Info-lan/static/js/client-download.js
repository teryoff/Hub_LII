(() => {
    const button = document.getElementById('downloadClient');
    if (!button) return;
    const error = document.getElementById('clientDownloadError');
    const spinner = document.getElementById('clientDownloadSpinner');
    const frames = ['⠙','⠸','⠴','⠦','⠇','⠋'];
    button.addEventListener('click', async () => {
        if (button.disabled) return;
        button.disabled = true;
        button.setAttribute('aria-busy', 'true');
        let frame = 0;
        spinner.textContent = frames[frame];
        spinner.hidden = false;
        const timer = setInterval(() => {
            frame = (frame + 1) % frames.length;
            spinner.textContent = frames[frame];
        }, 130);
        error.hidden = true;
        try {
            const response = await fetch('/download-client', {method: 'POST'});
            if (!response.ok || !response.headers.get('Content-Type')?.includes('zip')) {
                throw new Error('Не удалось подготовить клиент. Обновите страницу и повторите скачивание.');
            }
            const url = URL.createObjectURL(await response.blob());
            const link = document.createElement('a');
            link.href = url;
            link.download = 'агент для компов.zip';
            document.body.append(link);
            link.click();
            link.remove();
            setTimeout(() => URL.revokeObjectURL(url), 60000);
        } catch (failure) {
            ProjectNotice.report(error, failure.message);
            error.hidden = true;
        } finally {
            clearInterval(timer);
            spinner.hidden = true;
            spinner.textContent = '';
            button.removeAttribute('aria-busy');
            button.disabled = false;
        }
    });
})();
