(() => {
    const root = document.documentElement;
    const key = "network-lab-theme";
    const system = matchMedia("(prefers-color-scheme: dark)");
    function savedTheme() {
        try {
            return localStorage.getItem(key);
        } catch {
            return null;
        }
    }

    function applyTheme(theme) {
        root.dataset.theme = theme;
        const button = document.querySelector("#theme-toggle");
        if (button) button.setAttribute("aria-pressed", String(theme === "dark"));
    }

    const saved = savedTheme();
    applyTheme(saved === "light" || saved === "dark" ? saved : system.matches ? "dark" : "light");

    window.addEventListener("storage", event => {
        if (event.key !== key || !["light", "dark"].includes(event.newValue)) return;
        applyTheme(event.newValue);
        document.dispatchEvent(new Event("lab-theme-change"));
    });

    document.addEventListener("DOMContentLoaded", () => {
        const button = document.querySelector("#theme-toggle");
        if (!button) return;
        applyTheme(root.dataset.theme);
        button.addEventListener("click", () => {
            const theme = root.dataset.theme === "dark" ? "light" : "dark";
            try {
                localStorage.setItem(key, theme);
            } catch {
                // This page still supports switching when storage is disabled.
            }
            applyTheme(theme);
            document.dispatchEvent(new Event("lab-theme-change"));
        });
    });
})();
