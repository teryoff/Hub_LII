(() => {
    const form = document.querySelector('.login-form');
    const countdown = form.querySelector('.login-cooldown');
    const submit = form.querySelector('.login-submit');
    const deadline = Date.now() + Number(countdown.dataset.seconds || 0) * 1000;
    function tick() {
        const seconds = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
        countdown.hidden = seconds === 0;
        submit.disabled = seconds > 0;
        countdown.textContent = seconds ? `Повторная попытка через ${seconds} сек.` : '';
        if (seconds) window.setTimeout(tick, 200);
    }
    tick();
})();
