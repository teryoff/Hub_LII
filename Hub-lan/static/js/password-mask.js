(() => {
    const field = document.querySelector('.password-mask-field');
    if (!field) return;
    const input = field.querySelector('input');
    const mask = field.querySelector('.password-mask');
    const symbols = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz!@#$%&*+?<>/{}[]~^';

    function render() {
        if (document.hidden) return;
        // Generate the mask independently, using only the password length.
        const length = Math.min(input.value.length, Math.floor(mask.clientWidth / 8.5));
        mask.textContent = Array.from({ length }, () =>
            symbols[Math.floor(Math.random() * symbols.length)]
        ).join('');
    }

    field.classList.add('is-masked');
    input.addEventListener('input', render);
    input.addEventListener('change', render);
    window.addEventListener('pageshow', render);
    document.addEventListener('visibilitychange', render);
    render();
    window.setInterval(render, 200);
})();
