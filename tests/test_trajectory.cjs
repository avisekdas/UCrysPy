const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const {performance} = require("node:perf_hooks");

test("trajectory advances every frame, supports seeking and restores static analysis", async () => {
    const presented = [], committed = [], nodes = {}, listeners = {};
    for (const id of ["trajectory", "trajectory-play", "trajectory-prev", "trajectory-next",
        "trajectory-exit", "trajectory-index", "trajectory-interval", "trajectory-status"]) nodes[id] = {};
    nodes["trajectory-interval"].value = "0";
    const draw = async (figure, valid) => {
        if (!valid()) return false;
        presented.push(figure.index);
        return true;
    };
    const ctx = {
        document: {getElementById: id => nodes[id]},
        window: {addEventListener: (type, fn) => listeners[type] = fn},
        setTimeout, clearTimeout, AbortController, performance, draw, commit: index => committed.push(index),
        fetch: async url => ({ok: true, json: async () => ({index: Number(url.split("/").pop())})})
    };
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../ucryspy_web/linked_plot/trajectory.js"), "utf8"), ctx);
    const player = vm.runInContext("new TrajectoryPlayer(draw, commit)", ctx);
    const until = async condition => {
        const deadline = performance.now() + 1000;
        while (!condition()) {
            assert.ok(performance.now() < deadline, "playback event did not finish");
            await new Promise(resolve => setTimeout(resolve, 5));
        }
    };
    player.configure({url:"http://127.0.0.1:1234/token",count:5,initial:0}, JSON.stringify({index:"analysis"}));
    let consumed = 0;
    const keydown = (key, target) => listeners.keydown({key, target, preventDefault(){ consumed++; }});
    keydown("t");
    keydown(" ", {tagName:"INPUT"});
    keydown(" ", {tagName:"BUTTON", closest:() => true});
    assert.equal(player.playing,false);
    assert.equal(consumed,0);
    keydown(" ");
    assert.equal(player.playing,true);
    assert.equal(nodes["trajectory-play"].textContent, "Pause (Space)");
    keydown(" ");
    assert.equal(player.playing,false);
    assert.equal(consumed,2);
    keydown(" ");
    await until(() => !player.playing && player.index === 4);
    assert.deepEqual(presented,[0,1,2,3,4]);
    assert.equal(player.cache.size <= 4,true);
    assert.match(nodes["trajectory-status"].textContent,/ms\/frame.*End/);
    player.seek(2);
    await until(() => player.index === 2);
    assert.equal(presented.at(-1),2);
    await player.exit();
    assert.equal(presented.at(-1),"analysis");
    assert.equal(player.active,false);
    assert.equal(player.cache.size,0);
    assert.equal(nodes["trajectory-index"].value,1);
    assert.equal(nodes["trajectory-index"].max,5);
    nodes["trajectory-index"].value = "4";
    nodes["trajectory-index"].onchange();
    assert.deepEqual(committed,[3]);
    assert.equal(nodes["trajectory-index"].value,4);
    assert.equal(presented.at(-1),"analysis");
});


test("live charts use the same frame and update only the BOD intensities", async () => {
    const nodes = {};
    for (const id of ["live-analysis", "live-rdf-card", "live-bod-card", "live-rdf",
        "live-bod", "live-rdf-label", "live-bod-label"]) nodes[id] = {style: {}, on() {}, addEventListener() {}};
    const calls = [];
    const ctx = {
        document: {getElementById: id => nodes[id]},
        Plotly: {
            react: async (plot, data, layout) => {
                calls.push({plot, data});
                plot.layout = layout;
                if (layout.scene) {
                    plot._fullLayout = {scene: {...layout.scene, _scene: {glplot: {
                        setAspectratio() {},
                        redraw() {}
                    }}}};
                }
            },
            restyle: async (plot, values) => calls.push({plot, values}),
            relayout: async (plot, values) => {
                if (values["scene.aspectratio"]) plot.layout.scene.aspectratio = values["scene.aspectratio"];
            }
        }
    };
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../ucryspy_web/linked_plot/live_analysis.js"), "utf8"), ctx);
    const live = vm.runInContext("new LiveAnalysis(() => {})", ctx);
    const config = {url:"local", analyses:{rdf:{},bod:{}},
        bod_template: JSON.stringify({data:[{intensity:[0,0]}],layout:{scene:{}}})};
    await live.show({rdf:{r:[0,1],g:[0,2]},bod:{intensity:[1,0],count:2}},config,1,null);
    live.setBodZoom(1.6);
    await live.show({rdf:{r:[0,1],g:[1,3]},bod:{intensity:[0,1],count:4}},config,2,null,205);
    assert.equal(nodes["live-bod"].layout.scene.aspectratio.x, 1.6);
    assert.equal(nodes["live-rdf-label"].textContent,"Frame 3");
    assert.match(nodes["live-bod-label"].textContent,/Frame 3 · 4 bonds/);
    assert.equal(calls.filter(c => c.plot === nodes["live-bod"] && c.data).length,1);
    assert.deepEqual(Array.from(calls.at(-1).values.intensity[0]),[0,1]);
    await live.show({rdf:{error:"Box too small"},bod:{error:"Invalid shell",count:0}},config,3,null);
    assert.equal(nodes["live-rdf"].style.display,"none");
    assert.equal(nodes["live-bod"].style.display,"none");
    live.hide();
    assert.ok(nodes["live-analysis"].hidden);
});
