(function(){

    "use strict";

    if(window.__lanFetchGuardInstalled){

        return;

    }

    window.__lanFetchGuardInstalled = true;

    const nativeFetch =
        window.fetch.bind(window);

    const API_TIMEOUT_MS = 15000;

    function getRequestUrl(input){

        try{

            if(
                typeof Request !== "undefined" &&
                input instanceof Request
            ){

                return new URL(
                    input.url,
                    window.location.href
                );

            }

            return new URL(
                String(input),
                window.location.href
            );

        }

        catch(error){

            return null;

        }

    }

    function hasUploadBody(init){

        const body =
            init && init.body;

        return Boolean(
            body &&
            (
                (
                    typeof FormData !== "undefined" &&
                    body instanceof FormData
                ) ||
                (
                    typeof Blob !== "undefined" &&
                    body instanceof Blob
                ) ||
                (
                    typeof ArrayBuffer !== "undefined" &&
                    body instanceof ArrayBuffer
                )
            )
        );

    }

    function shouldGuardFetch(input, init){

        if(
            init &&
            init.signal
        ){

            return false;

        }

        if(hasUploadBody(init)){

            return false;

        }

        const url =
            getRequestUrl(input);

        return Boolean(
            url &&
            url.origin === window.location.origin &&
            url.pathname.startsWith("/api/")
        );

    }

    window.fetch = function(input, init){

        if(!shouldGuardFetch(input, init)){

            return nativeFetch(
                input,
                init
            );

        }

        const controller =
            new AbortController();

        const timer =
            window.setTimeout(
                () => controller.abort(),
                API_TIMEOUT_MS
            );

        const options =
            Object.assign(
                {},
                init || {},
                {
                    cache: init && init.cache ? init.cache : "no-store",
                    signal: controller.signal
                }
            );

        return nativeFetch(
            input,
            options
        ).finally(
            () => window.clearTimeout(
                timer
            )
        );

    };

    function wakeConnection(){

        if(document.hidden){

            return;

        }

        nativeFetch(
            `/favicon.ico?wake=${Date.now()}`,
            {
                cache: "no-store"
            }
        ).catch(
            () => {}
        );

    }

    document.addEventListener(
        "visibilitychange",
        wakeConnection
    );

    window.addEventListener(
        "pageshow",
        wakeConnection
    );

    window.addEventListener(
        "focus",
        wakeConnection
    );

    window.addEventListener(
        "online",
        wakeConnection
    );

})();