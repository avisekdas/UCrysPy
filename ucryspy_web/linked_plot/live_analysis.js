/* The live charts share the exact frame packet presented by the trajectory player. */
class LiveAnalysis {
    constructor(publish) {
        this.panel = document.getElementById("live-analysis");
        this.rdfCard = document.getElementById("live-rdf-card");
        this.bodCard = document.getElementById("live-bod-card");
        this.rdf = document.getElementById("live-rdf");
        this.bod = document.getElementById("live-bod");
        this.rdfLabel = document.getElementById("live-rdf-label");
        this.bodLabel = document.getElementById("live-bod-label");
        this.publish = publish;
        this.bodReady = false;
        this.bodZoom = 1;
        this.bod.addEventListener("wheel", event => {
            if (!this.visibleBod() || !event.deltaY) return;
            event.preventDefault();
            event.stopImmediatePropagation();
            const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? this.bodHeight : 1;
            this.setBodZoom(this.bodZoom * Math.exp(-.002 * unit * event.deltaY));
        }, {capture: true, passive: false});
        this.template = null;
        this.rdfHeight = this.bodHeight = 170;
        this.rdfWidth = this.bodWidth = 0;
    }

    bodAspect() {
        const zoom = this.bodZoom;
        return {x: zoom, y: zoom, z: zoom};
    }

    setBodZoom(zoom) {
        this.bodZoom = Math.max(.45, Math.min(3.5, zoom));
        if (!this.visibleBod()) return;
        const full = this.bod._fullLayout.scene;
        const aspect = this.bodAspect();
        // Wheel zoom in an orthographic scene scales its aspect. Keep the
        // input layout in sync so restyle and resize retain magnification.
        for (const scene of [this.bod.layout.scene, full]) {
            scene.aspectmode = "manual";
            scene.aspectratio = {...aspect};
        }
        full._scene.glplot.setAspectratio(aspect);
        full._scene.glplot.redraw();
    }

    hide() {
        this.panel.hidden = true;
    }

    async show(values, config, index, orientation, chartHeight = 170) {
        if (!values || !config?.analyses) {
            this.hide();
            return;
        }
        this.panel.hidden = false;
        this.rdfCard.hidden = !config.analyses.rdf;
        this.bodCard.hidden = !config.analyses.bod;

        const {panel: bg, ink: fg, line, edge} = config.palette || {};
        const plotConfig = {responsive: true, displaylogo: false, displayModeBar: false};
        const tasks = [];
        if (config.analyses.rdf) {
            const rdf = values.rdf;
            this.rdfLabel.textContent = "Frame " + (index + 1) +
                (rdf.error ? " · " + rdf.error : "");
            this.rdf.style.display = rdf.error ? "none" : "";
            if (!rdf.error) {
                this.rdfHeight = chartHeight;
                this.rdfWidth = this.rdf.clientWidth || 0;
                tasks.push(Plotly.react(this.rdf, [{
                    type: "scatter", mode: "lines", x: rdf.r, y: rdf.g,
                    line: {color: line, width: 2}, hovertemplate: "r=%{x:.4g}<br>g(r)=%{y:.4g}<extra></extra>"
                }], {
                    height: chartHeight, ...(this.rdfWidth ? {width: this.rdfWidth} : {}), margin: {l: 43, r: 10, t: 8, b: 33},
                    paper_bgcolor: bg, plot_bgcolor: bg,
                    font: {size: 10, color: fg},
                    xaxis: {gridcolor: edge, title: {text: "Distance", font: {size: 10}}},
                    yaxis: {gridcolor: edge, title: {text: "g(r)", font: {size: 10}}, rangemode: "tozero"},
                    uirevision: config.url
                }, plotConfig));
            }
        }
        if (config.analyses.bod) {
            const bod = values.bod;
            this.bodLabel.textContent = "Frame " + (index + 1) +
                (bod.error ? " · " + bod.error : " · " + bod.count.toLocaleString() + " bonds");
            this.bod.style.display = bod.error ? "none" : "";
            if (!bod.error) {
                if (!this.bodReady || this.template !== config.bod_template || this.theme !== config.theme) {
                    const figure = JSON.parse(config.bod_template);
                    figure.data[0].intensity = bod.intensity;
                    figure.layout.height = chartHeight;
                    this.bodHeight = chartHeight;
                    this.bodWidth = this.bod.clientWidth || 0;
                    if (this.bodWidth) figure.layout.width = this.bodWidth;
                    figure.layout.paper_bgcolor = bg;
                    figure.layout.scene.bgcolor = bg;
                    figure.layout.scene.aspectmode = "manual";
                    figure.layout.scene.aspectratio = this.bodAspect();
                    figure.layout.uirevision = "live-bod-camera";
                    if (orientation) {
                        const eye = Object.fromEntries(Object.entries(orientation.eye).map(([key, value]) => [key, value * 1.6]));
                        figure.layout.scene.camera = {...figure.layout.scene.camera, eye, up: orientation.up};
                    }
                    tasks.push(Plotly.react(this.bod, figure.data, figure.layout, plotConfig).then(() => {
                        if (!this.bodReady) {
                            this.bod.on("plotly_relayout", event => this.publish(event, this.bod));
                            this.bod.on("plotly_relayouting", event => this.publish(event, this.bod));
                        }
                        this.bodReady = true;
                        this.template = config.bod_template;
                        this.theme = config.theme;
                    }));
                } else {
                    tasks.push(Plotly.restyle(this.bod, {intensity: [bod.intensity]}, [0]).then(() =>
                        this.resizeBod(chartHeight)).then(() => this.setBodZoom(this.bodZoom)));
                }
            }
        }
        await Promise.all(tasks);
    }

    async resizeBod(height) {
        const width = this.bod.clientWidth || 0;
        if (this.visibleBod() && (this.bodHeight !== height || this.bodWidth !== width)) {
            this.bodHeight = height;
            this.bodWidth = width;
            await Plotly.relayout(this.bod, {height, ...(width ? {width} : {}),
                "scene.aspectmode": "manual", "scene.aspectratio": this.bodAspect()});
        }
    }

    async resize(height) {
        const tasks = [this.resizeBod(height)];
        const width = this.rdf.clientWidth || 0;
        if (!this.panel.hidden && !this.rdfCard.hidden && this.rdf.style.display !== "none" &&
            (this.rdfHeight !== height || this.rdfWidth !== width)) {
            this.rdfHeight = height;
            this.rdfWidth = width;
            tasks.push(Plotly.relayout(this.rdf, {height, ...(width ? {width} : {})}));
        }
        await Promise.all(tasks);
    }

    visibleBod() {
        return this.bodReady && !this.panel.hidden && !this.bodCard.hidden && this.bod.style.display !== "none";
    }
}
