/* Reuse the scene's depth-tested ID shaders at the exact displayed pixel.
 * The one-pixel target keeps raster work constant regardless of viewport size. */
const pickTargets = new WeakMap();

function exactPixelTarget(gl) {
    let target = pickTargets.get(gl);
    if (target && gl.isFramebuffer(target.framebuffer)) return target;

    const framebuffer = gl.createFramebuffer();
    const color = gl.createTexture();
    const depth = gl.createRenderbuffer();
    const currentRenderbuffer = gl.getParameter(gl.RENDERBUFFER_BINDING);
    const currentTexture = gl.getParameter(gl.TEXTURE_BINDING_2D);
    try {
        gl.bindFramebuffer(gl.FRAMEBUFFER, framebuffer);
        gl.bindTexture(gl.TEXTURE_2D, color);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
        gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, color, 0);
        gl.bindRenderbuffer(gl.RENDERBUFFER, depth);
        gl.renderbufferStorage(gl.RENDERBUFFER, gl.DEPTH24_STENCIL8 ?? gl.DEPTH_STENCIL, 1, 1);
        gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_STENCIL_ATTACHMENT, gl.RENDERBUFFER, depth);
        if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE) {
            gl.deleteFramebuffer(framebuffer);
            gl.deleteRenderbuffer(depth);
            gl.deleteTexture(color);
            return null;
        }
        target = {framebuffer, color, depth, pixel: new Uint8Array(4)};
        pickTargets.set(gl, target);
        return target;
    } finally {
        gl.bindRenderbuffer(gl.RENDERBUFFER, currentRenderbuffer);
        gl.bindTexture(gl.TEXTURE_2D, currentTexture);
    }
}

function pickPixelCoordinates(rect, width, height, clientX, clientY) {
    if (!rect.width || !rect.height || width < 1 || height < 1) return null;
    const x = Math.floor((clientX - rect.left) * width / rect.width);
    const fromTop = Math.floor((clientY - rect.top) * height / rect.height);
    if (x < 0 || x >= width || fromTop < 0 || fromTop >= height) return null;
    return {x, y: height - 1 - fromTop};
}

function particleFromPick(entry, pixel) {
    const {trace, mesh} = entry;
    // Plotly's mesh shader emits a triangle ID; its point glyph shader
    // emits a point index in the reverse byte order.
    const index = mesh ? pixel[1] + 256 * pixel[2] + 65536 * pixel[3]
                       : pixel[3] + 256 * pixel[2] + 65536 * pixel[1];
    const id = mesh ? trace.meta.faceParticleIds[index] : trace.customdata[index];
    return Number.isInteger(id) ? {id, curve: trace.index} : null;
}

function pickVisibleParticle(scene, clientX, clientY) {
    const renderer = scene?.glplot;
    const gl = renderer?.gl;
    if (!gl || gl.isContextLost()) return null;
    const width = gl.drawingBufferWidth, height = gl.drawingBufferHeight;
    const position = pickPixelCoordinates(renderer.canvas.getBoundingClientRect(), width, height, clientX, clientY);
    if (!position) return null;

    let candidates = [];
    for (const {data: trace, mesh, scatterPlot} of Object.values(scene.traces)) {
        if (trace.visible !== true || !Array.isArray(trace.customdata)) continue;
        if (mesh && Array.isArray(trace.meta?.faceParticleIds))
            candidates.push({trace, mesh, drawable: mesh});
        else if (scatterPlot && trace.mode === "markers")
            candidates.push({trace, drawable: scatterPlot});
    }
    if (!candidates.length) return null;

    const framebuffer = gl.getParameter(gl.FRAMEBUFFER_BINDING);
    const viewport = gl.getParameter(gl.VIEWPORT);
    const depthFunc = gl.getParameter(gl.DEPTH_FUNC), depthMask = gl.getParameter(gl.DEPTH_WRITEMASK);
    const colorMask = gl.getParameter(gl.COLOR_WRITEMASK);
    const clearColor = gl.getParameter(gl.COLOR_CLEAR_VALUE), clearDepth = gl.getParameter(gl.DEPTH_CLEAR_VALUE);
    const flags = [gl.BLEND, gl.DITHER, gl.SCISSOR_TEST, gl.CULL_FACE, gl.DEPTH_TEST];
    const enabled = flags.map(flag => gl.isEnabled(flag));
    try {
        const target = exactPixelTarget(gl);
        if (!target) return null;
        gl.bindFramebuffer(gl.FRAMEBUFFER, target.framebuffer);
        // Shift the full backing-store viewport to put the requested pixel
        // at (0,0). The draw uses the very same projection as the canvas.
        gl.viewport(-position.x, -position.y, width, height);
        for (const flag of flags.slice(0, -1)) gl.disable(flag);
        gl.enable(gl.DEPTH_TEST);
        gl.depthFunc(gl.LEQUAL);
        gl.depthMask(true);
        gl.colorMask(true, true, true, true);
        gl.clearColor(1, 1, 1, 1);
        gl.clearDepth(1);
        // The bundled Plotly point-pick shader accepts this optional scale
        // so its glyph footprint matches the visible Retina canvas.
        const matrices = {...renderer.cameraParams, ucryspyPickPixelRatio: renderer.pixelRatio};

        // Each draw can encode 254 trace slots. Resolve large species counts
        // by choosing a group by depth, then resolving within that group.
        while (candidates.length) {
            const stride = Math.ceil(candidates.length / 254);
            gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
            for (const [index, {drawable}] of candidates.entries()) {
                const previous = drawable.pickId;
                drawable.setPickBase(Math.floor(index / stride) + 1);
                try {
                    drawable.drawPick(matrices);
                } finally {
                    drawable.setPickBase(previous);
                }
            }
            gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, target.pixel);
            const slot = target.pixel[0] - 1;
            if (slot < 0 || slot * stride >= candidates.length) return null;
            if (stride === 1) return particleFromPick(candidates[slot], target.pixel);
            candidates = candidates.slice(slot * stride, (slot + 1) * stride);
        }
        return null;
    } finally {
        gl.bindFramebuffer(gl.FRAMEBUFFER, framebuffer);
        gl.viewport(...viewport);
        gl.depthFunc(depthFunc);
        gl.depthMask(depthMask);
        gl.colorMask(...colorMask);
        gl.clearColor(...clearColor);
        gl.clearDepth(clearDepth);
        flags.forEach((flag, index) => enabled[index] ? gl.enable(flag) : gl.disable(flag));
    }
}
