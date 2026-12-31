(() => {
    const handle = document.querySelector(".uc-panel-divider");
    const layout = handle?.closest('[data-testid="stHorizontalBlock"]');
    if (!layout || handle.dataset.ready) return;
    handle.dataset.ready = "true";

    const minimum = 220;
    const defaultWidth = 258;
    const storageKey = "ucryspy-analysis-width";
    const maximum = () => Math.max(minimum, layout.clientWidth - 350);
    const currentWidth = () =>
        layout.querySelector(".st-key-analysis_controls").getBoundingClientRect().width;

    function describeWidth() {
        handle.setAttribute("aria-valuemin", minimum);
        handle.setAttribute("aria-valuemax", Math.floor(maximum()));
        handle.setAttribute("aria-valuenow", Math.round(currentWidth()));
    }

    function resizeTo(width) {
        const clamped = Math.round(Math.max(minimum, Math.min(maximum(), width)));
        layout.style.setProperty("--uc-analysis-width", clamped + "px");
        try {
            sessionStorage.setItem(storageKey, String(clamped));
        } catch (_) { /* Dragging still works when storage is disabled. */ }
        describeWidth();
    }

    try {
        const preferred = Number(sessionStorage.getItem(storageKey));
        if (Number.isFinite(preferred) && preferred >= minimum)
            layout.style.setProperty("--uc-analysis-width", preferred + "px");
    } catch (_) { /* The stylesheet supplies the default width. */ }

    let drag;
    handle.addEventListener("pointerdown", event => {
        if (event.button !== 0 || drag) return;
        handle.focus({preventScroll: true});
        handle.setPointerCapture(event.pointerId);
        drag = {id: event.pointerId, x: event.clientX, width: currentWidth()};
        layout.classList.add("uc-resizing");
        event.preventDefault();
    });
    handle.addEventListener("pointermove", event => {
        if (drag?.id === event.pointerId)
            resizeTo(drag.width + event.clientX - drag.x);
    });
    handle.addEventListener("lostpointercapture", () => {
        drag = null;
        layout.classList.remove("uc-resizing");
    });
    handle.addEventListener("focus", describeWidth);
    handle.addEventListener("dblclick", () => resizeTo(defaultWidth));
    handle.addEventListener("keydown", event => {
        const width = currentWidth();
        const targets = {ArrowLeft: width - 16, ArrowRight: width + 16, Home: minimum, End: maximum()};
        if (!Object.hasOwn(targets, event.key)) return;
        event.preventDefault();
        resizeTo(targets[event.key]);
    });
})();
