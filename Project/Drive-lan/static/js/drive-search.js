export async function* searchDrive(term, root, signal) {
    const params = new URLSearchParams({q: term});
    if (root) params.set("root", root.id);
    const response = await fetch("/api/search?" + params, {signal, cache: "no-store"});
    if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.error || "Не удалось выполнить поиск");
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let remaining = "";
    try {
        while (true) {
            const {done, value} = await reader.read();
            if (done) return;
            const lines = (remaining + decoder.decode(value, {stream: true})).split("\n");
            remaining = lines.pop();
            for (const line of lines) {
                if (line) yield JSON.parse(line);
            }
        }
    } finally {
        await reader.cancel().catch(() => {});
    }
}
