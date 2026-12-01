(() => {
    function showCsrfNotice() {
        document.dispatchEvent(new Event('project:session-notice'));
        const show = () => window.ProjectNotice.session();
        if (window.ProjectNotice) show();
        else document.addEventListener('DOMContentLoaded', show, {once:true});
    }
    const originalFetch = window.fetch.bind(window);
    window.fetch = async (input, init) => {
        const url = new URL(input instanceof Request ? input.url : input, location.href);
        const options = {...(init || {})};
        const method = (options.method || (input instanceof Request ? input.method : 'GET')).toUpperCase();
        const csrf = document.querySelector('meta[name="csrf-token"]');
        if (url.origin === location.origin) {
            if (!['GET', 'HEAD', 'OPTIONS'].includes(method)) {
                const headers = new Headers(options.headers || (input instanceof Request ? input.headers : undefined));
                headers.set('X-CSRF-Token', csrf?.content || '');
                options.headers = headers;
            }
        }
        let response = await originalFetch(input, options);
        if (url.origin === location.origin && response.status === 403) {
            let body = await response.clone().json().catch(() => null);
            const mayRetry = method === 'PUT' && /^\/api\/playback\/sessions\/[^/]+$/.test(url.pathname);
            if (mayRetry && csrf && typeof options.body === 'string' && body?.code === 'csrf_failed'
                    && typeof body.csrf_token === 'string' && /^[a-f0-9]{64}$/.test(body.csrf_token)) {
                csrf.content = body.csrf_token;
                options.headers.set('X-CSRF-Token', csrf.content);
                response = await originalFetch(input, options);
                body = response.status === 403 ? await response.clone().json().catch(() => null) : null;
            }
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
