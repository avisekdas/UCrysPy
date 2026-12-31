// Exercise the browser event sequence independently of the Streamlit server.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

for (const shape of [false, true]) for (const action of ["keep", "color"]) test(
    (shape ? "Polyhedron surfaces" : "Point markers") + " toggle whole particles locally for " + action, async () => {
    const domEvents = {}, messages = [], redraws = [], canvas = {};
    const graph = {style: {}, on() {}, _fullLayout:{scene:{_scene:{glplot:{canvas}}}},
        addEventListener: (name, cb) => domEvents[name] = cb};
    const nodes = {plot: graph, picker: {offsetHeight: 36}, count: {}, remove: {}, keep: {}, color: {}, "particle-color": {value:"#a1b2c3"},
        trajectory: {offsetHeight: 0}, "trajectory-play": {}, "trajectory-prev": {}, "trajectory-next": {},
        "trajectory-exit": {}, "trajectory-index": {}, "trajectory-interval": {value:"250"}, "trajectory-status": {}, "trajectory-zoom-in": {}, "trajectory-zoom-out": {},
        "live-analysis": {}, "live-rdf-card": {}, "live-bod-card": {}, "live-rdf": {}, "live-bod": {addEventListener() {}},
        "live-rdf-label": {}, "live-bod-label": {}};
    const window = {};
    const ctx = {
        document: {getElementById: id => nodes[id]}, location: {origin: "local"},
        window: {addEventListener: (name, cb) => window[name] = cb},
        parent: {postMessage: m => messages.push(m)}, console,
        BroadcastChannel: class {}, sessionStorage: {getItem: () => null},
        requestAnimationFrame: cb => setImmediate(cb), clearTimeout, setTimeout,
        pickVisibleParticle: (_, x) => x === 10 ? {id:0, curve:0} : x === 20 ? {id:42, curve:0} : null,
        Plotly: {react: async (g, data) => {g.data = data;},
            restyle: async (_, colors) => redraws.push((colors.facecolor || colors["marker.color"])[0])}
    };
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../ucryspy_web/linked_plot/trajectory.js"), "utf8"), ctx);
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../ucryspy_web/linked_plot/live_analysis.js"), "utf8"), ctx);
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../ucryspy_web/linked_plot/camera.js"), "utf8"), ctx);
    const figure = {layout: {height: 570}, data: [
        shape ? {type:"mesh3d", customdata:[0,0,0,42,42,42], color:"blue", facecolor:["red","blue"], meta:{faceParticleIds:[0,42]}}
              : {mode: "markers", customdata: [0, 42], marker: {color: ["red","blue"]}}]};
    window.message({source: ctx.parent, data: {type: "streamlit:render",
        args: {channel: "test", picker_key: "p1", frame_ref:{source:"file",index:3,count:4}, figure: JSON.stringify(figure)}}});
    const settled = () => vm.runInContext("rendering", ctx);
    await settled();
    const pointer = (x, target = canvas) => ({button:0, clientX:x, clientY:10, target});
    const click = x => domEvents.click(pointer(x));
    const down = x => domEvents.pointerdown(pointer(x));
    down(10); click(10); click(10);  // repeated hit event from one physical press
    down(20); domEvents.pointermove({clientX:38,clientY:22}); click(20);
    down(30); click(30);            // background
    domEvents.pointerdown(pointer(10, {})); click(10); // a toolbar or legend press
    await settled();
    assert.equal(nodes.count.textContent, "1 selected");
    assert.deepEqual(Array.from(redraws[0]), shape ? ["#ffb000","blue"] : ["#ffb000", "blue"]);
    down(20); click(20);
    down(10); click(10);
    await settled();
    const commits = () => messages.filter(m => m.type === "streamlit:setComponentValue");
    assert.equal(commits().length, 0);
    assert.deepEqual(Array.from(redraws.at(-1)), shape ? ["red","#ffb000"] : ["red","#ffb000"]);
    nodes[action].onclick(); nodes[action].onclick();
    assert.equal(commits().length, 1);
    assert.deepEqual(JSON.parse(JSON.stringify(commits()[0].value)), {picker:"p1",source:"file",index:3,action,ids:[42], ...(action === "color" ? {color:"#a1b2c3"} : {})});
});


test("orthographic viewport zoom preserves particle depth through static and live frames", async () => {
    const nodes = new Map(), events = {};
    const getNode = id => {
        if (!nodes.has(id)) nodes.set(id, {style:{}, offsetHeight:0, on(){},
            addEventListener(name, cb){ if (id === "plot") events[name] = cb; }});
        return nodes.get(id);
    };
    let current = {eye:{x:3,y:1,z:1}, center:{x:1,y:1,z:1},
                   up:{x:0,y:0,z:1}, projection:{type:"orthographic"}};
    let aspect = {x:2,y:1,z:.5}, redraws = 0;
    const glplot = {zNear: .01, zFar: 1000, getAspectratio:() => ({...aspect}),
        setAspectratio: a => {aspect = a;}, redraw: () => {redraws++;}};
    const graph = getNode("plot");
    graph.layout = {scene:{aspectmode:"data"}};
    graph._fullLayout = {scene:{_scene:{getCamera:() => current, glplot}}};
    const ctx = {
        document: {getElementById:getNode}, location:{origin:"local"},
        window:{addEventListener(){}}, parent:{postMessage(){}},
        console, clearTimeout, setTimeout, requestAnimationFrame:fn => setImmediate(fn),
        Plotly: {
            relayout: async (_, settings) => {current = settings["scene.camera"];},
            react: async (_, data, layout) => {
                assert.equal(layout.scene.aspectmode, "data");
                assert.ok(layout.scene.uirevision);
                current = layout.scene.camera;
                // Emulate Plotly recomputing the base aspect from the new data.
                aspect = data[0].base;
                graph.layout = layout;
            }
        }
    };
    vm.createContext(ctx);
    for (const script of ["trajectory.js","live_analysis.js","camera.js"])
        vm.runInContext(fs.readFileSync(path.join(__dirname,"../ucryspy_web/linked_plot",script),"utf8"),ctx);
    const settled = () => vm.runInContext("rendering",ctx);
    const magnified = (axis, expected) => assert.ok(Math.abs(aspect[axis] - expected) < 1e-9);
    vm.runInContext('ready = true; fitViewport = true;',ctx);
    // The same renderer handles mouse-wheel zoom even without a trajectory.
    const wheel = deltaY => events.wheel({deltaY, deltaMode:0, preventDefault(){}, stopImmediatePropagation(){}});
    for (let i = 0; i < 10; i++) wheel(-120);
    await settled();
    magnified("x",24);
    const radius = .5 * Math.hypot(aspect.x, aspect.y, aspect.z);
    const distance = Math.hypot(current.eye.x, current.eye.y, current.eye.z);
    assert.ok(radius > distance, "front particles used to cross the near plane at this zoom");
    assert.ok(glplot.zNear < distance - radius);
    assert.ok(glplot.zFar > distance + radius);
    assert.equal(glplot.zNear, -glplot.zFar);
    aspect = {x:2,y:1,z:.5};
    vm.runInContext('publish({"scene.aspectmode":"data"})',ctx);

    vm.runInContext('player.config = {count: 2}; player.active = true;',ctx);
    getNode("trajectory-zoom-in").onclick();
    getNode("trajectory-zoom-in").onclick();
    await settled();
    magnified("x", 3.125);
    magnified("y", 1.5625);
    magnified("z", .78125);
    assert.equal(current.eye.x,3);
    assert.equal(current.center.x,1);
    assert.equal(current.projection.type,"orthographic");
    assert.equal(graph.layout.scene.aspectmode, "manual");
    assert.equal(graph.layout.scene.aspectratio.x, aspect.x);
    assert.ok(redraws);
    await vm.runInContext('drawTrajectoryFrame({layout:{height:570,scene:{}},data:[{base:{x:1,y:2,z:.5}}]},()=>true)',ctx);
    magnified("x", 1.5625);
    magnified("y", 3.125);
    magnified("z", .78125);
    assert.ok(glplot.zFar > Math.hypot(3,1,1) + .5 * Math.hypot(1.5625,3.125,.78125));
    getNode("trajectory-zoom-out").onclick();
    await settled();
    magnified("x", 1.25);
    magnified("y", 2.5);
    let prevented = 0, stopped = 0;
    // Playback and paused/preview states share the same mouse-wheel path.
    for (const [active, deltaY] of [[true,-120],[false,120]]) {
        vm.runInContext("player.active = "+active,ctx);
        events.wheel({deltaY, deltaMode:0, preventDefault(){prevented++;},
            stopImmediatePropagation(){stopped++;}});
        await settled();
        magnified("x", active ? 1.25*Math.exp(.4) : 1.25);
    }
    assert.equal(prevented,2);
    assert.equal(stopped,2);
    // Reset camera to default must also clear the independent zoom state.
    aspect = {x:1,y:2,z:.5};
    vm.runInContext('publish({"scene.aspectmode":"data"})',ctx);
    await vm.runInContext('drawTrajectoryFrame({layout:{height:570,scene:{}},data:[{base:{x:1,y:2,z:.5}}]},()=>true)',ctx);
    magnified("x",1);
    magnified("y",2);
});

test("Option A shrinks the viewport only when playing with both plots", () => {
    const nodes = new Map();
    const getNode = id => {
        if (!nodes.has(id)) nodes.set(id, {style:{}, offsetHeight:0, clientWidth:0,
            on(){}, addEventListener(){}});
        return nodes.get(id);
    };
    const graph = getNode("plot"), workspace = getNode("scene-workspace");
    workspace.clientWidth = graph.clientWidth = 580;
    const panel = {clientHeight:620, clientTop:1, scrollTop:0,
        getBoundingClientRect:()=>({top:100})};
    let frameTop = 150;
    const ctx = {
        document:{getElementById:getNode}, location:{origin:"local"},
        window:{addEventListener(){}, frameElement:{closest:()=>panel,
            getBoundingClientRect:()=>({top:frameTop})}},
        parent:{getComputedStyle:()=>({paddingBottom:"8px"}), postMessage(){}},
        console, clearTimeout, setTimeout, requestAnimationFrame(){}
    };
    vm.createContext(ctx);
    for (const script of ["trajectory.js","live_analysis.js","camera.js"])
        vm.runInContext(fs.readFileSync(path.join(__dirname,"../ucryspy_web/linked_plot",script),"utf8"),ctx);
    const evalJS = source => vm.runInContext(source,ctx);
    evalJS("fitViewport = true");
    getNode("trajectory").offsetHeight = 82;
    assert.equal(evalJS("desiredHeight(false)"),479);
    assert.equal(evalJS("desiredHeight(true,{analyses:{rdf:true}})"),479);
    assert.equal(evalJS("desiredHeight(true,{analyses:{bod:true}})"),479);
    assert.equal(evalJS("desiredHeight(false,{analyses:{rdf:true,bod:true}})"),479);
    assert.equal(evalJS("desiredHeight(true,{analyses:{rdf:true,bod:true}})"),286);
    const liveFigure = evalJS("(()=>{const f={layout:{}};fitFigureLayout(f);return f;})()");
    assert.equal(liveFigure.layout.width,580);
    assert.equal(liveFigure.layout.margin.autoexpand,false);
    assert.equal(liveFigure.layout.legend.yanchor,"bottom");
    // The height stays constant when the viewport is scrolled.
    panel.scrollTop = 100; frameTop -= 100;
    assert.equal(evalJS("availableHeight()"),561);
    // A narrow window stacks two charts and reserves two chart rows.
    panel.clientHeight = 1000; workspace.clientWidth = 330;
    assert.equal(evalJS("desiredHeight(true,{analyses:{rdf:true,bod:true}})"),513);
    // Standalone plots keep their original height and scientific styling.
    evalJS("fitViewport = false; naturalHeight = 320");
    assert.equal(evalJS("desiredHeight(false)"),320);
    assert.equal(evalJS("(()=>{const f={layout:{}};fitFigureLayout(f);return Object.keys(f.layout).length;})()"),0);
});


test("map a CSS click to the backing pixel, then decode exact face or point IDs", () => {
    const ctx = vm.createContext({});
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../ucryspy_web/linked_plot/picking.js"), "utf8"), ctx);
    function evaluate(script) { return JSON.parse(JSON.stringify(vm.runInContext(script, ctx))); }
    assert.deepEqual(evaluate("pickPixelCoordinates({left:51,top:27,width:300,height:200},600,400,201.75,127.75)"),
        {x:301,y:198});
    assert.equal(evaluate("pickPixelCoordinates({left:51,top:27,width:300,height:200},600,400,351,127)"), null);
    assert.deepEqual(evaluate("particleFromPick({mesh:true,trace:{index:2,meta:{faceParticleIds:[6,41]}}},[1,1,0,0])"),
        {id:41,curve:2});
    assert.deepEqual(evaluate("particleFromPick({trace:{index:4,customdata:[9,22]}},[1,0,0,1])"),
        {id:22,curve:4});
});

test("entering selection sends the displayed trajectory frame before enabling edits", async () => {
    const nodes = new Map(), messages = [];
    const getNode = id => {
        if (!nodes.has(id)) nodes.set(id, {style:{},offsetHeight:0,on(){},addEventListener(){}});
        return nodes.get(id);
    };
    const ctx = vm.createContext({
        document:{getElementById:getNode}, location:{origin:"local"},
        window:{addEventListener(){}}, parent:{postMessage:m=>messages.push(m)},
        console, clearTimeout, setTimeout
    });
    for (const script of ["trajectory.js","live_analysis.js","camera.js"])
        vm.runInContext(fs.readFileSync(path.join(__dirname,"../ucryspy_web/linked_plot",script),"utf8"),ctx);
    await vm.runInContext(`channel={}; player.config={count:7}; pickerKey=null;
        displayedPlaybackFrame={source:"file",index:5};
        render({fit_viewport:false,picker_key:"p",frame_ref:{source:"file",index:0,count:7}})`,ctx);
    await vm.runInContext(`render({fit_viewport:false,picker_key:"p",frame_ref:{source:"file",index:0,count:7}})`,ctx);
    const values = messages.filter(m => m.type === "streamlit:setComponentValue");
    assert.equal(values.length,1);
    assert.deepEqual(JSON.parse(JSON.stringify(values[0].value)),{source:"file",index:5,picker:"p",action:"select_frame"});
    assert.equal(vm.runInContext("pickerKey",ctx),null);
    assert.equal(getNode("trajectory").inert,true);
});
