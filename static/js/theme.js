(function () {
    var root = document.documentElement;
    var button = document.querySelector('.theme-toggle');

    try {
        if (window.localStorage.getItem('theme') === 'dark') {
            root.dataset.theme = 'dark';
        }
    } catch (error) {}

    if (!button) return;

    function update() {
        var dark = root.dataset.theme === 'dark';
        button.hidden = false;
        button.setAttribute('aria-pressed', String(dark));
        button.textContent = dark ? '☀' : '◐';
        button.setAttribute('aria-label', dark ? 'Светлая тема' : 'Тёмная тема');
    }

    update();
    button.addEventListener('click', function () {
        var dark = root.dataset.theme !== 'dark';
        if (dark) root.dataset.theme = 'dark';
        else delete root.dataset.theme;
        try { window.localStorage.setItem('theme', dark ? 'dark' : 'light'); } catch (error) {}
        update();
    });
}());
