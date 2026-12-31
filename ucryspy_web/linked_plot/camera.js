/* Share only eye direction and up vector. Each plot retains its pan and zoom. */
const graph = document.getElementById("plot");
const workspace = document.getElementById("scene-workspace");
let channel, storageKey, orientation, lastFigure, lastTrajectory, ready = false;
let pickerKey, frameRef, displayedPlaybackFrame, pendingFrame, pendingSeek;
let seekSequence = 0;
const selected = new Set();
let scheduled = false;
let rendering = Promise.resolve();
// The orthographic projection has no distance-based magnification. Store the
// zoom separately from the scene camera and recompute the unzoomed aspect
// ratio on every frame (including trajectories with changing box dimensions).
let viewportZoom = 1, baseAspect = null, sceneRevision = 0;
const axes = ["x", "y", "z"];

function prepareViewportScene(figure) {
    const scene = figure.layout.scene;
    // Ignore Plotly's saved aspectratio from a preceding frame. Camera and
    // zoom are explicitly restored below; the data-derived proportions may vary.
    scene.uirevision = "viewport-view-" + (++sceneRevision);
    scene.aspectmode = "data";
    delete scene.aspectratio;
}

/** Enclose the complete ortho scene in depth, even if zoom puts its front
 * surfaces behind the camera position. The viewport can still crop in X/Y. */
function fitViewportDepth(gl, aspect, eye) {
    // Plotly centers the model and maps each dimension to the scene aspect.
    // The half-diagonal bounds depth for any camera rotation. Include the
    // camera's offset and a margin for points and box lines.
    const radius = .5 * Math.hypot(aspect.x, aspect.y, aspect.z);
    const extent = Math.hypot(eye.x, eye.y, eye.z) + radius + 1;
    gl.zNear = -extent;
    gl.zFar = extent;
}

function applyViewportAspect() {
    const scene = graph._fullLayout.scene;
    const gl = scene._scene.glplot;
    const aspect = Object.fromEntries(axes.map(k => [k, baseAspect[k] * viewportZoom]));
    // Use the same WebGL scale as Plotly's orthographic wheel zoom. Updating
    // only this scale avoids rebuilding thousands of particles on each scroll.
    // Keep input and full layout consistent so resize, rotate and pan cannot
    // reset the magnification. A fresh data aspect is calculated per frame.
    for (const layout of [graph.layout.scene, scene]) {
        layout.aspectmode = "manual";
        layout.aspectratio = {...aspect};
    }
    fitViewportDepth(gl, aspect, camera().eye);
    gl.setAspectratio(aspect);
    gl.redraw();
}

function restoreViewportAspect() {
    if (camera().projection?.type !== "orthographic") {
        baseAspect = null;
        return;
    }
    baseAspect = graph._fullLayout.scene._scene.glplot.getAspectratio();
    applyViewportAspect();
}

/** Send a Streamlit component protocol message to the embedding page. */
function notifyParent(type, fields) {
    parent.postMessage({isStreamlitMessage: true, type: "streamlit:" + type, ...fields}, location.origin);
}

// Fit only the main simulation component. The separate static BOD keeps
// its own compact scientific-figure height.
let fitViewport = false, naturalHeight = 570, showingLive = false;
let fittedPanel = null, panelObserver = null, resizeQueued = false;
let sentHeight = -1, liveChartHeight = 170;

function locateViewport() {
    try {
        return window.frameElement?.closest(".st-key-crystal_viewport") || null;
    } catch (_) {
        return null; // Fallback when embedded outside the local Streamlit page.
    }
}

function availableHeight() {
    if (!fitViewport) return null;
    const panel = locateViewport();
    if (!panel) return null;
    const offset = window.frameElement.getBoundingClientRect().top -
        panel.getBoundingClientRect().top + panel.scrollTop - panel.clientTop;
    const padding = parseFloat(parent.getComputedStyle(panel).paddingBottom) || 0;
    return Math.max(0, Math.floor(panel.clientHeight - offset - padding - 2));
}

/** Reserve chart space while keeping the largest possible 3D drawing area. */
function sceneHeight(budget, toolbars, chartHeight, fallback, live) {
    if (budget === null) return fallback;
    return Math.max(live ? 205 : 300, budget - toolbars - chartHeight);
}

/** Only the two-chart dock shares the viewport's height. A single chart
 * sits below the full-height viewport in the scrollable right workspace. */
function desiredHeight(live, config) {
    if (!fitViewport) return naturalHeight;
    const bars = toolbar.offsetHeight + player.bar.offsetHeight;
    const budget = availableHeight();
    const width = workspace?.clientWidth || graph.clientWidth || 0;
    const dock = !!(live && config?.analyses?.rdf && config?.analyses?.bod);
    const rows = width < 350 ? 2 : 1;
    const usable = budget === null ? naturalHeight : budget - bars;
    liveChartHeight = dock ? Math.max(122, Math.min(210, Math.floor(usable * .31 / rows))) : 210;
    const chartSpace = dock ? rows * (liveChartHeight + 35) + 10 : 0;
    return sceneHeight(budget, bars, chartSpace, naturalHeight, dock);
}

function fitFigureLayout(figure) {
    if (!fitViewport) return;
    // Keep Plotly in sync when the workspace width changes.
    if (graph.clientWidth > 0) figure.layout.width = graph.clientWidth;
    // Keep the species legend inside a corner so Plotly does not reserve
    // a separate strip below the scene. The entire canvas can render particles.
    figure.layout.legend = {...figure.layout.legend, orientation: "h",
        x: .015, y: .015, xanchor: "left", yanchor: "bottom",
        bgcolor: figure.layout.paper_bgcolor, font: {size: 12}};
    figure.layout.margin = {...figure.layout.margin, t: 2, b: 2, autoexpand: false};
}

function sendFrameHeight() {
    const plotHeight = graph.offsetHeight || parseFloat(graph.style.height) || naturalHeight;
    const workspaceHeight = workspace?.offsetHeight ||
        plotHeight + player.bar.offsetHeight + liveCharts.panel.offsetHeight;
    const height = Math.ceil(workspaceHeight + toolbar.offsetHeight);
    if (sentHeight === height) return;
    sentHeight = height;
    notifyParent("setFrameHeight", {height});
}

/** A browser window/sidebar resize updates the plot, not the simulation data. */
function scheduleViewportResize() {
    if (!fitViewport || !ready || resizeQueued) return;
    resizeQueued = true;
    rendering = rendering.then(async () => {
        resizeQueued = false;
        if (!fitViewport || !ready) return;
        const height = desiredHeight(showingLive, player.config);
        const width = graph.clientWidth;
        if (Math.abs(height - parseFloat(graph.style.height)) > 2 ||
                (width && Math.abs(width - graph._fullLayout.width) > 2)) {
            const current = camera();
            graph.style.height = height + "px";
            await Plotly.relayout(graph, {height, ...(width ? {width} : {}), "scene.camera": current});
        }
        if (showingLive) await liveCharts.resize(liveChartHeight);
        sendFrameHeight();
    }).catch(console.error);
}

function observeViewport() {
    const panel = fitViewport ? locateViewport() : null;
    if (panel === fittedPanel) return;
    panelObserver?.disconnect();
    fittedPanel = panel;
    if (panel && typeof ResizeObserver !== "undefined") {
        panelObserver = new ResizeObserver(scheduleViewportResize);
        panelObserver.observe(panel);
    }
}

/** Extract a rotation independently of the camera distance. */
function cameraOffset(camera) {
    const center = camera.center || {x: 0, y: 0, z: 0};
    return {x: camera.eye.x - center.x, y: camera.eye.y - center.y, z: camera.eye.z - center.z};
}

function rotation(camera) {
    const eye = cameraOffset(camera);
    const {up} = camera;
    const length = Math.hypot(eye.x, eye.y, eye.z);
    if (!length) return null;
    return {eye: {x: eye.x / length, y: eye.y / length, z: eye.z / length},
            up: {x: up.x, y: up.y, z: up.z}};
}

/** Compare rotations with tolerance for WebGL camera rounding. */
function matches(a, b) {
    return a && b && ["eye", "up"].every(v =>
        ["x", "y", "z"].every(k => Math.abs(a[v][k] - b[v][k]) < 1e-5));
}

/** Read the live camera, including changes during a drag. */
function camera(plot = graph) {
    return plot._fullLayout.scene._scene.getCamera();
}

/** Apply the shared direction while retaining each plot's own zoom and pan. */
function syncPlot(plot) {
    const current = camera(plot);
    if (matches(rotation(current), orientation)) return;
    const offset = cameraOffset(current);
    const distance = Math.hypot(offset.x, offset.y, offset.z);
    const eye = Object.fromEntries(Object.entries(orientation.eye)
        .map(([k,v]) => [k,(current.center?.[k] || 0) + v*distance]));
    Plotly.relayout(plot, {"scene.camera": {...current, eye, up: orientation.up}});
}

/** Coalesce browser updates and apply the latest orientation once per frame. */
function follow() {
    if (!ready || scheduled || !orientation) return;
    scheduled = true;
    requestAnimationFrame(() => {
        scheduled = false;
        syncPlot(graph);
        if (liveCharts.visibleBod()) syncPlot(liveCharts.bod);
    });
}

/** Forward interactive rotations while suppressing echoes and zoom-only events. */
function publish(event, plot = graph) {
    // Plotly's existing Reset camera controls restore the data aspect mode.
    // Reset our independent zoom state too, otherwise the next frame would
    // reinstate a magnification the viewer just reset.
    const view = plot === graph && fitViewport;
    const cameraChanged = Object.keys(event).some(k => k.startsWith("scene.camera"));
    if (view && event["scene.aspectmode"] === "data") {
        viewportZoom = 1;
        restoreViewportAspect();
    }
    if (!cameraChanged) return;
    const current = camera(plot);
    if (view && current.projection?.type === "orthographic") {
        const gl = graph._fullLayout.scene._scene.glplot;
        fitViewportDepth(gl, gl.getAspectratio(), current.eye);
    }
    const next = rotation(event["scene.camera"]?.eye && event["scene.camera"]?.up
                          ? event["scene.camera"] : current);
    if (!next || matches(next, orientation)) return;
    orientation = next;
    sessionStorage.setItem(storageKey, JSON.stringify(next));
    channel.postMessage(next);
    follow();
}

// Keep picks in the viewport. Only a committed modification reruns Streamlit.
const toolbar = document.getElementById("picker");
let gesture, committing = false;
graph.addEventListener("pointerdown", event => {
    const scene = graph._fullLayout?.scene?._scene;
    gesture = pickerKey && event.button === 0 && event.target === scene?.glplot?.canvas ?
        {x: event.clientX, y: event.clientY, used: false} : null;
}, true);
graph.addEventListener("pointermove", event => {
    if (gesture && Math.hypot(event.clientX - gesture.x, event.clientY - gesture.y) > 4)
        gesture.used = true;
}, true);
graph.addEventListener("pointercancel", () => { gesture = null; }, true);

function showSelection() {
    document.getElementById("count").textContent = selected.size + " selected";
    for (const action of ["remove", "keep", "color"])
        document.getElementById(action).disabled = committing || !selected.size;
}
for (const action of ["remove", "keep", "color"]) {
    document.getElementById(action).onclick = () => {
        if (!pickerKey || !selected.size || committing) return;
        committing = true;
        showSelection();
        const edit = {picker: pickerKey, source: frameRef.source, index: frameRef.index,
                      action, ids: Array.from(selected)};
        if (action === "color") edit.color = document.getElementById("particle-color").value;
        notifyParent("setComponentValue", {dataType: "json", value: edit});
    };
}

function colorSelection(trace) {
    const base = trace.meta.baseColor;
    const ids = trace.meta.faceParticleIds || trace.customdata;
    return Array.from(ids, (id, index) =>
        selected.has(id) ? "#ffb000" : Array.isArray(base) ? base[index] : base);
}

function isParticle(trace) {
    return trace && Array.isArray(trace.customdata) &&
        (trace.mode === "markers" || trace.type === "mesh3d");
}

graph.addEventListener("click", event => {
    const start = gesture;
    gesture = null;
    if (!pickerKey || committing || !start || start.used || event.button !== 0 ||
            Math.hypot(event.clientX - start.x, event.clientY - start.y) > 4) return;
    const scene = graph._fullLayout?.scene?._scene;
    if (event.target !== scene?.glplot?.canvas) return;
    const hit = pickVisibleParticle(scene, event.clientX, event.clientY);
    if (!hit) return;

    if (selected.has(hit.id)) selected.delete(hit.id);
    else selected.add(hit.id);
    showSelection();

    const key = pickerKey;
    rendering = rendering.then(async () => {
        if (pickerKey !== key) return;
        const trace = graph.data[hit.curve];
        const colorField = trace.type === "mesh3d" ? "facecolor" : "marker.color";
        await Plotly.restyle(graph, {[colorField]: [colorSelection(trace)]}, [hit.curve]);
    }).catch(console.error);
}, true);

const liveCharts = new LiveAnalysis(publish);

/** Queue the scene and all enabled charts as one frame presentation. */
function drawTrajectoryFrame(packet, valid, config, index) {
    const task = rendering.then(async () => {
        if (!valid()) return false;
        const figure = packet.figure || packet;
        const analysis = packet.analysis;
        figure.layout.uirevision = "keep-camera";
        const current = ready ? camera() : null;
        if (current) figure.layout.scene.camera = current;
        if (fitViewport) prepareViewportScene(figure);
        if (!analysis) liveCharts.hide();
        naturalHeight = figure.layout.height || 570;
        showingLive = !!analysis;
        const height = desiredHeight(showingLive, config);
        figure.layout.height = height;
        fitFigureLayout(figure);
        graph.style.height = height + "px";
        await Promise.all([
            Plotly.react(graph, figure.data, figure.layout,
                {responsive: true, scrollZoom: !fitViewport, displaylogo: false, toImageButtonOptions: {scale: 3}}),
            liveCharts.show(analysis, config, index, orientation || (current && rotation(current)), liveChartHeight)
        ]);
        // On the first live frame the measured chart rows may differ from
        // their estimate (for example when a chart reports an error).
        if (fitViewport) {
            const fittedHeight = desiredHeight(showingLive, config);
            const width = graph.clientWidth;
            if (Math.abs(fittedHeight - height) > 2 ||
                    (width && Math.abs(width - graph._fullLayout.width) > 2)) {
                graph.style.height = fittedHeight + "px";
                await Plotly.relayout(graph, {height: fittedHeight, ...(width ? {width} : {})});
            }
            if (showingLive) await liveCharts.resize(liveChartHeight);
        }
        if (fitViewport) restoreViewportAspect();
        displayedPlaybackFrame = config ? {source: config.source, index} : null;
        follow();
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        sendFrameHeight();
        return true;
    });
    rendering = task.catch(console.error);
    return task;
}

const player = new TrajectoryPlayer(drawTrajectoryFrame, index => {
    // A committed slider move selects a working snapshot. Automatic
    // playback stays browser-side and does not rerun the analysis app.
    pendingSeek = Date.now() + "-" + (++seekSequence);
    notifyParent("setComponentValue", {dataType: "json", value: {
        action: "seek_frame", source: player.config.source, index, request: pendingSeek
    }});
});

/** Change camera distance about its current center, keeping orientation and pan. */
function zoomCamera(current, factor) {
    const offset = cameraOffset(current);
    const distance = Math.hypot(offset.x, offset.y, offset.z);
    if (!distance || !Number.isFinite(factor) || factor <= 0) return current;
    const target = Math.min(100, Math.max(.05, distance * factor));
    const eye = Object.fromEntries(Object.entries(offset)
        .map(([key, value]) => [key, (current.center?.[key] || 0) + value * target / distance]));
    return {...current, eye};
}

// Serialize zoom changes with frame draws. Coalesce wheel events received
// during a render so the next frame starts with the latest camera distance.
let pendingZoom = 1, zoomQueued = false;
function requestViewportZoom(factor) {
    if (!ready || !fitViewport) return;
    pendingZoom *= factor;
    if (zoomQueued) return;
    zoomQueued = true;
    const task = rendering.then(async () => {
        const amount = pendingZoom;
        pendingZoom = 1;
        zoomQueued = false;
        if (!ready || !fitViewport) return;
        const current = camera();
        if (current.projection?.type === "orthographic") {
            viewportZoom = Math.max(.1, Math.min(12, viewportZoom / amount));
            if (!baseAspect) baseAspect = graph._fullLayout.scene._scene.glplot.getAspectratio();
            applyViewportAspect();
        } else {
            await Plotly.relayout(graph, {"scene.camera": zoomCamera(current, amount)});
        }
    });
    rendering = task.catch(console.error);
}

document.getElementById("trajectory-zoom-in").onclick = () => requestViewportZoom(.8);
document.getElementById("trajectory-zoom-out").onclick = () => requestViewportZoom(1.25);
const resetView = document.getElementById("trajectory-reset");
if (resetView) resetView.onclick = () => {
    rendering = rendering.then(() => {
        if (!ready || !fitViewport) return;
        const cameraDefaults = JSON.parse(player.staticFigure).layout.scene.camera;
        return Plotly.relayout(graph, {"scene.aspectmode": "data", "scene.camera": cameraDefaults});
    }).catch(console.error);
};

graph.addEventListener("wheel", event => {
    if (!ready || !fitViewport || !event.deltaY) return;
    // Handle both mouse wheel and vertical trackpad scrolling/pinch ourselves
    // so Plotly cannot apply a second zoom to the same event.
    event.preventDefault();
    event.stopImmediatePropagation();
    const delta = event.deltaY * (event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? 200 : 1);
    requestViewportZoom(Math.exp(Math.max(-120, Math.min(120, delta)) / 300));
}, {capture: true, passive: false});

/** Draw the Python figure and restore the current session orientation on mount. */
async function render(args) {
    if (!channel) {
        storageKey = "ucryspy-camera-" + args.channel;
        channel = new BroadcastChannel(storageKey);
        orientation = JSON.parse(sessionStorage.getItem(storageKey));
        channel.onmessage = ({data}) => { orientation = data; follow(); };
    }
    const changedFit = fitViewport !== !!args.fit_viewport;
    fitViewport = !!args.fit_viewport;
    observeViewport();
    const shown = displayedPlaybackFrame;
    if (args.picker_key && !pickerKey && shown && shown.source === args.frame_ref?.source &&
            shown.index !== args.frame_ref.index) {
        // Lock the frame that actually finished drawing. Keep it on screen
        // until Python acknowledges its matching frame and original IDs.
        if (pendingFrame !== args.picker_key) {
            pendingFrame = args.picker_key;
            player.cancel();
            player.bar.inert = true;
            player.update("Preparing particle selection…");
            notifyParent("setComponentValue", {dataType: "json",
                value: {...shown, picker: pendingFrame, action: "select_frame"}});
        }
        return;
    }
    pendingFrame = null;
    player.bar.inert = false;
    const trajectory = args.picker_key ? null : args.trajectory;
    const sameSource = trajectory && player.config && trajectory.source === player.config.source;
    const confirmedSeek = !!pendingSeek && pendingSeek === args.frame_ref?.seek_id;
    if (pendingSeek && sameSource && !confirmedSeek) return;
    pendingSeek = null;
    frameRef = args.frame_ref;
    const changedPicker = pickerKey !== args.picker_key;
    if (changedPicker) {
        pickerKey = args.picker_key;
        selected.clear();
        committing = false;
        gesture = null;
        toolbar.hidden = !pickerKey;
        showSelection();
    }
    const root = document.documentElement;
    if (root) {
        root.style.colorScheme = args.theme || "light";
        for (const [name, value] of Object.entries(args.palette || {}))
            root.style.setProperty("--uc-" + name, value);
    }
    const signature = JSON.stringify(trajectory || null);
    if (!confirmedSeek && !changedPicker && !changedFit &&
            args.figure === lastFigure && signature === lastTrajectory) {
        scheduleViewportResize();
        return;
    }
    const frameChanged = sameSource && trajectory.initial !== player.config.initial;
    const manualSeek = confirmedSeek || frameChanged;
    const resume = sameSource && player.active ? {
        index: manualSeek ? trajectory.initial : player.index,
        playing: !manualSeek && player.playing
    } : null;
    const current = ready && fitViewport ? camera() : null;
    player.configure(trajectory, args.figure);
    displayedPlaybackFrame = null;
    liveCharts.hide();
    const figure = JSON.parse(args.figure);
    if (pickerKey) {
        const label = document.getElementById("picker-frame");
        if (label) label.textContent = frameRef.count > 1 ? "Frame " + (frameRef.index + 1) + " / " + frameRef.count : "";
        figure.layout.hovermode = false;
        for (const trace of figure.data.filter(isParticle)) {
            if (trace.type === "mesh3d") {
                trace.meta = {...trace.meta, baseColor: trace.facecolor};
                trace.facecolor = colorSelection(trace);
            } else {
                trace.meta = {baseColor: trace.marker.color};
                trace.marker.color = colorSelection(trace);
            }
        }
    }
    naturalHeight = figure.layout.height || 570;
    showingLive = false;
    const height = desiredHeight(false);
    graph.style.height = height + "px";
    figure.layout.height = height;
    fitFigureLayout(figure);
    figure.layout.uirevision = "keep-camera";
    if (fitViewport) {
        prepareViewportScene(figure);
        if (current) figure.layout.scene.camera = current;
    }
    await Plotly.react(graph, figure.data, figure.layout,
        {responsive: true, scrollZoom: !fitViewport, displaylogo: false, toImageButtonOptions: {scale: 3}});
    if (fitViewport) restoreViewportAspect();
    if (!ready) {
        graph.on("plotly_relayouting", event => publish(event, graph));
        graph.on("plotly_relayout", event => publish(event, graph));
        ready = true;
    }
    lastFigure = args.figure;
    lastTrajectory = signature;
    follow();
    sendFrameHeight();
    scheduleViewportResize();
    if (resume) player.seek(resume.index, resume.playing);
}

window.addEventListener("resize", scheduleViewportResize);
window.addEventListener("message", event => {
    if (event.source === parent && event.data.type === "streamlit:render")
        rendering = rendering.then(() => render(event.data.args)).catch(console.error);
});
notifyParent("componentReady", {apiVersion: 1});
