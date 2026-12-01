(() => {
    function showCsrfNotice() {
        document.dispatchEvent(new Event('project:session-notice'));
        document.dispatchEvent(new Event('share:session-notice'));
        const show = () => window.ProjectNotice.session();
        if (window.ProjectNotice) show();
        else document.addEventListener('DOMContentLoaded', show, {once:true});
    }
    const originalFetch = window.fetch.bind(window);
    window.fetch = async (input, init) => {
        const url = new URL(input instanceof Request ? input.url : input, location.href);
        const options = {...(init || {})};
        if (url.origin === location.origin) {
            const method = (options.method || (input instanceof Request ? input.method : 'GET')).toUpperCase();
            if (!['GET', 'HEAD', 'OPTIONS'].includes(method)) {
                const headers = new Headers(options.headers || (input instanceof Request ? input.headers : undefined));
                headers.set('X-CSRF-Token', document.querySelector('meta[name="csrf-token"]')?.content || '');
                options.headers = headers;
            }
        }
        const response = await originalFetch(input, options);
        if (url.origin === location.origin && response.status === 403) {
            const body = await response.clone().json().catch(() => null);
            if (body?.code === 'csrf_failed') showCsrfNotice();
        }
        if (url.origin === location.origin && response.status === 401) {
            const data = await response.clone().json().catch(() => ({}));
            if (data.login_url) location.assign(data.login_url);
        }
        if (url.origin === location.origin && response.headers.get('X-Service-Access') === 'denied') {
            location.assign('/');
        }
        return response;
    };
})();
