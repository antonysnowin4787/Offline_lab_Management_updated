/* Light/dark theme switch and the mouse-following background glow.
   Load in <head> (not deferred) so the saved theme applies before the page paints. */
(function () {
    var KEY = 'lab-theme';
    var root = document.documentElement;

    function saved() {
        try { return localStorage.getItem(KEY); } catch (e) { return null; }
    }
    function preferred() {
        var s = saved();
        if (s === 'light' || s === 'dark') return s;
        return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
    }
    function apply(theme) {
        root.setAttribute('data-theme', theme);
        var btn = document.getElementById('theme-toggle');
        if (btn) {
            btn.textContent = theme === 'dark' ? '☀️' : '🌙';
            btn.title = theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode';
            btn.setAttribute('aria-label', btn.title);
        }
        // Pages (e.g. the code editor) can follow along
        window.dispatchEvent(new CustomEvent('themechange', { detail: { theme: theme } }));
    }

    apply(preferred());

    window.labTheme = {
        get: function () { return root.getAttribute('data-theme') || 'light'; },
        set: function (theme) {
            try { localStorage.setItem(KEY, theme); } catch (e) { /* private mode */ }
            // Fade colours only while switching, so normal page updates stay instant
            root.classList.add('theme-switching');
            apply(theme);
            setTimeout(function () { root.classList.remove('theme-switching'); }, 350);
        },
        toggle: function () { this.set(this.get() === 'dark' ? 'light' : 'dark'); }
    };

    function setup() {
        if (!document.getElementById('theme-bg')) {
            var bg = document.createElement('div');
            bg.id = 'theme-bg';
            bg.setAttribute('aria-hidden', 'true');
            document.body.prepend(bg);
        }
        if (!document.getElementById('theme-toggle')) {
            var btn = document.createElement('button');
            btn.id = 'theme-toggle';
            btn.type = 'button';
            btn.addEventListener('click', function () { window.labTheme.toggle(); });
            document.body.appendChild(btn);
        }
        apply(window.labTheme.get());

        // Mouse glow: update at most once per frame; skip for reduced motion
        if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
        var x = 0, y = 0, pending = false;
        window.addEventListener('pointermove', function (e) {
            x = e.clientX; y = e.clientY;
            if (pending) return;
            pending = true;
            requestAnimationFrame(function () {
                root.style.setProperty('--mx', x + 'px');
                root.style.setProperty('--my', y + 'px');
                pending = false;
            });
        }, { passive: true });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', setup);
    } else {
        setup();
    }
})();
