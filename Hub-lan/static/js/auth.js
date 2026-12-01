"use strict";
(() => {
    function showCsrfNotice() {
        document.dispatchEvent(new Event('project:session-notice'));
        const show = () => window.ProjectNotice.session();
        if (window.ProjectNotice) show();
        else document.addEventListener('DOMContentLoaded', show, {once:true});
    }
    const nativeFetch = window.fetch.bind(window);
    window.fetch = async function (input, options) {
        const url = new URL(input instanceof Request ? input.url : String(input), location.href);
        const method = String(options?.method || (input instanceof Request ? input.method : 'GET')).toUpperCase();
        if (url.origin === location.origin && !['GET', 'HEAD', 'OPTIONS'].includes(method)) {
            const headers = new Headers(options?.headers || (input instanceof Request ? input.headers : undefined));
            const token = document.querySelector('meta[name="csrf-token"]')?.content;
            if (token) headers.set('X-CSRF-Token', token);
            options = { ...options, headers };
        }
        const response = await nativeFetch(input, options);
        if (url.origin === location.origin && response.status === 403) {
            const body = await response.clone().json().catch(() => null);
            if (body?.code === 'csrf_failed') showCsrfNotice();
        }
        if (url.origin === location.origin && url.pathname.startsWith("/api/") && response.status === 401) {
            location.replace("/login?next=" + encodeURIComponent(location.pathname + location.search));
        }
        return response;
    };
})();
