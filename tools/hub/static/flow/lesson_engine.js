// Lesson playback engine: no DOM, so it runs (and is tested) under node too.
// State machine idle -> playing -> paused -> interrupted, after OpenMAIC's playback engine
// (lib/playback/engine.ts, MIT, https://github.com/THU-MAIC/OpenMAIC @ 36aa75ebbcfdaebda6627f2efe643299741493ea;
// THIRD_PARTY/OpenMAIC-LICENSE): actions of a scene run in order; speech waits for its reading time (240 ms a
// word, at least 2 s, divided by speed) or, with a voice, until the voice says it's done (hold/release); effects
// wait a short fixed time; a `check` hands over to Flow's own check cards and waits there.
//   idle        nothing playing (start, or after stop / the last scene)
//   playing     the clock runs
//   paused      the student paused (space); resume carries on from the same moment of the same action
//   interrupted the student stepped out to ask or to answer a check; resume carries on from the next action
// A generation number makes timers from before a seek/stop/pause harmless (as in theirs).

export const MS_PER_WORD = 240, MIN_SPEECH_MS = 2000;
const FX_MS = { spotlight: 700, laser: 600, wb_text: 500, wb_latex: 600, wb_table: 700, wb_code: 700, wb_shape: 400, wb_line: 400, wb_chart: 800 };

export function speechMs(text, speed = 1) {
  const words = String(text || "").split(/\s+/).filter(Boolean).length;
  return Math.max(MIN_SPEECH_MS, words * MS_PER_WORD) / Math.max(0.5, Math.min(2, speed || 1));
}

export function actionMs(a, speed = 1) {
  if (a.type === "speech") return speechMs(a.text, speed);
  if (a.type === "pause") return (a.ms || 1000) / Math.max(0.5, Math.min(2, speed || 1));
  if (a.type === "check") return 0;
  return FX_MS[a.type] ?? 400;
}

// lesson: {scenes:[{actions:[...]}]}
// hooks: onAction(action, {scene, index}) -> "hold" to wait for release(); onScene(sceneIndex) (draw the scene
//        from scratch); onMode(mode, why); onCheck(action, sceneIndex); onEnd()
// clock: {now, schedule(fn, ms) -> handle, cancel(handle)} (setTimeout by default)
export function createEngine(lesson, hooks = {}, clock = null) {
  const C = clock || { now: () => Date.now(), schedule: (fn, ms) => setTimeout(fn, ms), cancel: (h) => clearTimeout(h) };
  const scenes = lesson.scenes || [];
  let mode = "idle", why = "", scene = 0, index = 0, speed = 1, gen = 0;
  let timer = null, started = 0, carried = 0, need = 0, holding = false, onlyScene = null;

  const setMode = (m, w = "") => { mode = m; why = w; hooks.onMode?.(m, w); };
  const clearTimer = () => { if (timer != null) C.cancel(timer); timer = null; };
  const elapsed = () => carried + (mode === "playing" && !holding ? C.now() - started : 0);

  function finishScene() {
    if (onlyScene != null || scene >= scenes.length - 1) {   // the end (or the one scene asked for)
      clearTimer(); gen++; setMode("idle", "ended"); hooks.onEnd?.(); return;
    }
    scene++; index = 0; hooks.onScene?.(scene); run(gen);
  }

  function waitThen(ms, g) {
    clearTimer();
    need = ms; started = C.now();
    timer = C.schedule(() => { if (g !== gen || mode !== "playing") return; timer = null; advance(g); }, Math.max(0, ms - carried));
  }

  function advance(g) {
    if (g !== gen) return;
    carried = 0; holding = false; index++;
    run(g);
  }

  function run(g) {
    if (g !== gen || mode !== "playing") return;
    const acts = scenes[scene]?.actions || [];
    if (index >= acts.length) return finishScene();
    const a = acts[index];
    if (a.type === "check") {   // hand over; resume() (or skipCheck) carries on after it
      clearTimer(); carried = 0; index++;
      setMode("interrupted", "check"); hooks.onCheck?.(a, scene); return;
    }
    let r = null;
    if (!carried) {   // drawn only when starting fresh; a drawing error must never stall the lesson
      try { r = hooks.onAction?.(a, { scene, index }); } catch (err) { console.error("lesson action failed", a.type, err); }
    }
    if (r === "hold") { holding = true; started = C.now(); return; }
    waitThen(actionMs(a, speed), g);
  }

  const api = {
    get mode() { return mode; }, get why() { return why; }, get scene() { return scene; }, get index() { return index; },
    get speed() { return speed; },
    // fraction of the current action done (for the caption's sentence highlight); 1 while held by a voice is unknown -> 0
    progress() { return need && !holding ? Math.min(1, elapsed() / need) : 0; },
    play(fromScene = null, { only = false } = {}) {
      if (fromScene != null) return api.seek(fromScene, { autoplay: true, only });
      if (mode === "playing") return;
      if (mode === "paused" || mode === "interrupted") return api.resume();
      gen++; index = 0; carried = 0; onlyScene = null; hooks.onScene?.(scene); setMode("playing"); run(gen);
    },
    pause() {
      if (mode !== "playing") return;
      carried = holding ? carried : elapsed(); clearTimer(); gen++;
      setMode("paused", "user");
    },
    resume() {
      if (mode !== "paused" && mode !== "interrupted") return;
      gen++; setMode("playing");
      if (holding) { const a = scenes[scene].actions[index]; holding = false; carried = 0; const r = hooks.onAction?.(a, { scene, index, again: true }); if (r === "hold") { holding = true; started = C.now(); return; } waitThen(actionMs(a, speed), gen); return; }
      if (carried && index < (scenes[scene]?.actions || []).length) { waitThen(actionMs(scenes[scene].actions[index], speed), gen); return; }
      run(gen);
    },
    toggle() { mode === "playing" ? api.pause() : api.play(); },
    interrupt(reason = "ask") {
      if (mode !== "playing" && mode !== "paused") return;
      carried = mode === "playing" && !holding ? elapsed() : carried; clearTimer(); gen++;
      setMode("interrupted", reason);
    },
    release() {   // the voice finished the held speech
      if (!holding || mode !== "playing") { holding = false; return; }
      holding = false; carried = 0; advance(gen);
    },
    seek(n, { autoplay = null, only = false } = {}) {
      if (!scenes.length) return;
      const play = autoplay ?? (mode === "playing");
      clearTimer(); gen++;
      scene = Math.max(0, Math.min(scenes.length - 1, n)); index = 0; carried = 0; holding = false;
      onlyScene = only ? scene : null;
      hooks.onScene?.(scene);
      if (play) { setMode("playing"); run(gen); } else setMode(mode === "idle" ? "idle" : "paused", "seek");   // always said, so a paused player can preview
    },
    next() { if (scene < scenes.length - 1) api.seek(scene + 1); },
    prev() { api.seek(scene > 0 && index <= 1 ? scene - 1 : scene); },
    stop() { clearTimer(); gen++; carried = 0; holding = false; setMode("idle", "stopped"); },
    setSpeed(x) {
      const s = Math.max(0.5, Math.min(2, Number(x) || 1));
      if (mode === "playing" && !holding && need) {   // keep the same fraction of the current action
        const frac = Math.min(1, elapsed() / need), a = scenes[scene].actions[index];
        speed = s; carried = frac * actionMs(a, s); clearTimer(); gen++; waitThen(actionMs(a, s), gen);
      } else speed = s;
    },
  };
  return api;
}
