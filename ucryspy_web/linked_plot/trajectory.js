/* Sequential playback of bounded-memory, on-demand frames. */
class TrajectoryPlayer {
    constructor(draw, commitFrame) {
        this.draw = draw;
        this.bar = document.getElementById("trajectory");
        this.playButton = document.getElementById("trajectory-play");
        this.backButton = document.getElementById("trajectory-prev");
        this.nextButton = document.getElementById("trajectory-next");
        this.exitButton = document.getElementById("trajectory-exit");
        this.slider = document.getElementById("trajectory-index");
        this.interval = document.getElementById("trajectory-interval");
        this.status = document.getElementById("trajectory-status");
        this.generation = 0;
        this.cache = new Map();
        this.playButton.onclick = () => this.toggle();
        this.backButton.onclick = () => this.seek(this.index - 1);
        this.nextButton.onclick = () => this.seek(this.index + 1);
        this.exitButton.onclick = () => this.exit();
        this.slider.onchange = () => {
            if (!this.config) return;
            const index = Number(this.slider.value) - 1;
            this.cancel();
            this.active = true;
            this.update("Loading…");
            this.slider.value = index + 1;
            commitFrame(index);
        };

        this.keyboard = event => {
            if (!this.config || event.defaultPrevented || event.repeat || event.ctrlKey || event.metaKey || event.altKey ||
                /^(INPUT|TEXTAREA|SELECT)$/.test(event.target?.tagName) || event.target?.isContentEditable) return;
            const key = event.key.toLowerCase();
            if (key === " " || event.code === "Space") {
                // Let focused controls handle Space as usual. The play
                // button already receives a native click when focused.
                if (event.target?.closest?.('button, a, summary, [role="button"], [role="checkbox"], [role="slider"], [role="combobox"]')) return;
                this.toggle();
            }
            else if (this.active && key === "escape") this.exit();
            else if (this.active && key === "arrowleft") this.seek(this.index - 1);
            else if (this.active && key === "arrowright") this.seek(this.index + 1);
            else return;
            event.preventDefault();
        };
        window.addEventListener("keydown", this.keyboard);
        try {
            // The local Streamlit component and its parent share an origin.
            // Space also works outside the iframe when no control owns it.
            if (window.parent !== window) {
                window.parent.addEventListener("keydown", this.keyboard);
                window.addEventListener("pagehide", () =>
                    window.parent.removeEventListener("keydown", this.keyboard), {once: true});
            }
        } catch (_) { /* Keyboard shortcuts remain available inside the viewport. */ }
    }

    configure(config, staticFigure) {
        this.cancel();
        this.clearCache();
        this.config = config && config.count > 1 ? config : null;
        this.staticFigure = staticFigure;
        this.index = this.config ? this.config.initial : 0;
        this.active = false;
        this.presented = false;
        this.bar.hidden = !this.config;
        if (this.config) {
            this.slider.max = this.config.count;
            this.update();
        }
    }

    cancel() {
        this.generation++;
        this.playing = false;
        clearTimeout(this.timer);
        this.lastPresented = null;
    }

    clearCache() {
        for (const entry of this.cache.values()) entry.controller.abort();
        this.cache.clear();
    }

    load(index) {
        if (this.cache.has(index)) return this.cache.get(index).promise;
        const controller = new AbortController();
        const entry = {controller};
        entry.promise = fetch(this.config.url + "/" + index, {signal: controller.signal})
            .then(response => {
                if (!response.ok) throw new Error("Frame request failed (" + response.status + ")");
                return response.json();
            }).catch(error => {
                if (this.cache.get(index) === entry) this.cache.delete(index);
                throw error;
            });
        this.cache.set(index, entry);
        return entry.promise;
    }

    prefetch(index) {
        // Keep at most the current frame, its previous frame, and two lookahead frames.
        for (const [key, entry] of this.cache) {
            if (key < index - 1 || key > index + 2) {
                entry.controller.abort();
                this.cache.delete(key);
            }
        }
        for (let next = index + 1; next <= Math.min(index + 2, this.config.count - 1); next++) {
            this.load(next).catch(() => {}); // retry failed prefetches when actually needed
        }
    }

    update(message = "") {
        if (!this.config) return;
        this.slider.value = this.index + 1;
        this.playButton.textContent = this.playing ? "Pause (Space)" : this.active ? (this.index === this.config.count - 1 ? "Replay (Space)" : "Resume (Space)") : "Play trajectory (Space)";
        this.exitButton.disabled = !this.active;
        this.backButton.disabled = this.index <= 0;
        this.nextButton.disabled = this.index >= this.config.count - 1;
        this.status.textContent = "Frame " + (this.index + 1) + " / " + this.config.count +
            (message ? " · " + message : "");
    }

    toggle() {
        if (!this.config) return;
        if (this.playing) {
            this.cancel();
            this.update("Paused");
            return;
        }
        const start = this.index >= this.config.count - 1 ? 0 : this.index + (this.active && this.presented ? 1 : 0);
        this.cancel();
        this.active = true;
        this.playing = true;
        this.update("Loading…");
        this.present(start, this.generation);
    }

    seek(index, play = false) {
        if (!this.config) return;
        this.cancel();
        this.active = true;
        this.playing = play;
        this.update("Loading…");
        this.present(Math.max(0, Math.min(index, this.config.count - 1)), this.generation);
    }

    async present(index, generation) {
        const valid = () => generation === this.generation && this.active;
        try {
            const pending = this.load(index);
            this.prefetch(index);
            const frame = await pending;
            if (!valid()) return;
            const renderStart = performance.now();
            if (!await this.draw(frame, valid, this.config, index) || !valid()) return;
            const now = performance.now();
            const transition = this.lastPresented === null ? null : Math.round(now - this.lastPresented);
            this.lastPresented = now;
            this.index = index;
            this.presented = true;
            if (this.playing && index === this.config.count - 1) this.playing = false;
            const timing = transition === null ? "Ready" : transition + " ms/frame" +
                (transition >= 1000 ? " · slow" : "");
            this.update(timing + (index === this.config.count - 1 ? " · End" : ""));
            if (this.playing) {
                const wait = Math.max(0, Number(this.interval.value) - (now - renderStart));
                this.timer = setTimeout(() => this.present(index + 1, generation), wait);
            }
        } catch (error) {
            if (!valid()) return;
            this.cancel();
            this.update("Paused · " + error.message);
        }
    }

    async exit() {
        if (!this.active) return;
        this.cancel();
        this.clearCache();
        this.active = false;
        this.presented = false;
        this.index = this.config.initial;
        const version = this.generation;
        this.update();
        await this.draw(JSON.parse(this.staticFigure), () => version === this.generation && !this.active);
    }
}
