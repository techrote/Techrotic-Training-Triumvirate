/* Commander World Observatory. No external assets, model calls or local storage.
 * The server owns every transition; this client sends bounded proposals only.
 */
"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const list = value => Array.isArray(value) ? value : [];
  const object = value => value && typeof value === "object" && !Array.isArray(value) ? value : {};
  const text = (id, value) => { $(id).textContent = String(value); };
  const pretty = value => JSON.stringify(value, null, 2);
  const posKey = p => p[0] + "," + p[1];
  const clamp = (v, min, max) => Math.max(min, Math.min(max, v));
  const terrainColors = {
    plains: "#284b3a", forest: "#244334", marsh: "#324849",
    ridge: "#4c5350", water: "#183b50", ruins: "#4b4940", bridge: "#675a3e"
  };
  const roleColors = { scout: "#90d6b2", engineer: "#e7be7c", hauler: "#9fbad8", medic: "#daaca2" };
  const roleGlyphs = { scout: "S", engineer: "E", hauler: "H", medic: "M" };
  const resourceColors = { timber: "#c9ba82", alloy: "#b3c6d7", rations: "#c4d092", medicine: "#e8a69b", lumen: "#ede1a0" };
  const styleDescriptions = {
    steward: "A measured caretaker of people, supplies and shared work.",
    pathfinder: "An inquisitive scout, alert to incomplete maps and changing routes.",
    quartermaster: "A practical allocator of cargo, effort and scarce materials."
  };
  let state = null;
  let token = "";
  let refreshSequence = 0;
  let view = "commander";
  let busy = false;
  let running = false;
  let timer = null;
  let selectedUnit = null;
  let selectedCell = null;
  let inspection = null;
  let mapGeometry = null;
  let studioGeometry = null;
  let studio = null;
  let rawDirty = false;
  let catalogue = [];
  const queued = new Map();

  function el(tag, className, value) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (value !== undefined) node.textContent = String(value);
    return node;
  }
  function empty(container, message) {
    container.replaceChildren(el("p", "empty", message));
  }
  function showError(error) {
    pause();
    text("error-notice", error instanceof Error ? error.message : error);
    $("error-notice").hidden = false;
    text("connection-state", "Action stopped — inspect the message below");
  }
  function clearError() {
    $("error-notice").hidden = true;
    text("error-notice", "");
  }
  async function api(path, { body, raw = false } = {}) {
    const options = { cache: "no-store", credentials: "same-origin" };
    if (body !== undefined) {
      options.method = "POST";
      options.headers = { "Content-Type": "application/json", "X-Worldlab-Token": token };
      options.body = raw ? body : JSON.stringify(body);
    }
    const response = await fetch(path, options);
    let value;
    try { value = await response.json(); }
    catch (_) { throw new Error("Local server returned an unreadable response. No retry was sent."); }
    if (!response.ok) throw new Error(value.error || "Local authority refused this request.");
    return value;
  }
  async function refresh() {
    const requestedView = view;
    const sequence = ++refreshSequence;
    let nextState;
    try {
      nextState = await api("/api/state?view=" + requestedView);
    } catch (error) {
      // A slow response or error from a superseded view must not relabel or
      // interrupt the current surface. In particular, observer data must never
      // overwrite a newer commander projection after rapid toggle clicks.
      if (sequence === refreshSequence && requestedView === view) throw error;
      return;
    }
    if (sequence !== refreshSequence || requestedView !== view) return;
    if (nextState.view !== requestedView) throw new Error("Authority returned a mismatched information surface.");
    state = nextState;
    token = state.csrf_token;
    if (!selectedUnit || !list(state.world.units).some(unit => unit.id === selectedUnit)) {
      selectedUnit = list(state.world.units)[0]?.id || null;
    }
    render();
  }
  async function mutate(path, body, options = {}) {
    if (busy) return false;
    busy = true;
    controls();
    try {
      clearError();
      await api(path, { body, raw: Boolean(options.raw) });
      await refresh();
      return true;
    } catch (error) {
      showError(error);
      return false;
    } finally {
      busy = false;
      controls();
    }
  }
  function pause() {
    running = false;
    if (timer !== null) window.clearTimeout(timer);
    timer = null;
    controls();
  }
  async function advance() {
    if (!state || busy) return false;
    if (state.replay.mode) {
      if (state.replay.cursor >= state.replay.length) return false;
      return mutate("/api/replay/seek", { cursor: state.replay.cursor + 1 });
    }
    if (state.done) return false;
    return mutate("/api/step", { mode: "scripted", actions: [] });
  }
  async function playLoop() {
    if (!running) return;
    const ok = await advance();
    const ended = state && (state.replay.mode
      ? state.replay.cursor >= state.replay.length
      : state.done);
    if (!ok || ended) { pause(); return; }
    if (running) timer = window.setTimeout(playLoop, Number($("speed-select").value));
  }
  function togglePlay() {
    if (running) { pause(); return; }
    if (!state || busy) return;
    running = true;
    controls();
    void playLoop();
  }
  function controls() {
    const replay = Boolean(state?.replay.mode);
    const ended = state && (replay ? state.replay.cursor >= state.replay.length : state.done);
    $("play-button").disabled = !state || (Boolean(ended) && !running) || (busy && !running);
    $("step-button").disabled = !state || busy || Boolean(ended);
    $("wait-button").disabled = !state || busy || replay || Boolean(ended);
    $("reset-button").disabled = busy;
    $("preset-reload").disabled = busy || !catalogue.some(item => item.id === $("scenario-select").value);
    $("queue-button").disabled = !state || busy || replay || Boolean(ended);
    $("orders-submit").disabled = !state || busy || replay || Boolean(ended) || queued.size === 0;
    $("play-label").textContent = running ? "Pause" : (replay ? "Play replay" : "Run commander");
    $("play-symbol").textContent = running ? "Ⅱ" : "▶";
    $("replay-cursor").disabled = busy;
    if (state && $("error-notice").hidden) {
      text("connection-state", replay ? "Verified replay · read-only"
        : state.done ? (state.success ? "Expedition complete" : "Expedition ended")
        : running ? "Scripted commander active" : "Authority ready · local only");
    }
  }
  function setConfig() {
    if (!state) return;
    const exists = catalogue.some(item => item.id === state.scenario.id);
    if (!exists && !$("scenario-select").querySelector('option[data-custom="true"]')) {
      const option = el("option", "", state.scenario.title + " (authored)");
      option.value = state.scenario.id;
      option.dataset.custom = "true";
      $("scenario-select").append(option);
    }
    $("scenario-select").value = state.scenario.id;
    $("seed-input").value = state.scenario.seed;
    $("style-select").value = state.controller.style;
    styleDescription();
  }
  function styleDescription() {
    text("style-description", styleDescriptions[$("style-select").value]);
  }
  async function resetWorld(regenerate = false) {
    pause();
    if (!$("seed-input").checkValidity() || !Number.isSafeInteger(Number($("seed-input").value))) {
      showError("World seed must be an integer between 0 and 2147483647.");
      return;
    }
    const id = $("scenario-select").value;
    const seed = Number($("seed-input").value);
    let ok;
    if (!catalogue.some(item => item.id === id) && id === state?.scenario.id) {
      const document = await api("/api/scenario");
      document.seed = seed;
      ok = await mutate("/api/scenario/apply", { scenario: document, style: $("style-select").value });
    } else {
      ok = await mutate("/api/reset", { scenario_id: id, seed, style: $("style-select").value, regenerate });
    }
    if (ok) {
      queued.clear();
      selectedCell = null;
      inspection = null;
      setConfig();
      render();
    }
  }
  async function setView(nextView) {
    if (!state || busy) return;
    view = nextView;
    try { await refresh(); }
    catch (error) { showError(error); }
  }
  function render() {
    if (!state) return;
    const world = state.world;
    text("scenario-title", state.scenario.title);
    text("scenario-description", state.scenario.description);
    text("run-identity", state.scenario.id + " / SEED " + state.scenario.seed);
    text("tick-value", String(world.tick).padStart(3, "0"));
    const objectives = list(world.objectives);
    text("objectives-value", objectives.filter(o => o.status === "complete").length + " / " + objectives.length);
    const known = state.diagnostics.observed_cells / Math.max(1, state.diagnostics.map_cells);
    text("known-value", Math.round(known * 100) + "%");
    $("view-commander").classList.toggle("active", view === "commander");
    $("view-observer").classList.toggle("active", view === "observer");
    $("view-commander").setAttribute("aria-pressed", view === "commander");
    $("view-observer").setAttribute("aria-pressed", view === "observer");
    $("view-notice").classList.toggle("observer", view === "observer");
    text("view-notice", view === "observer"
      ? "Privileged observer surface — hidden truth is visible here and never reaches the controller."
      : "Fog conceals unobserved cells. Faded terrain is remembered, not current.");
    text("event-surface", view === "observer" ? "PRIVILEGED OBSERVER EVENTS" : "COMMANDER-VISIBLE EVENTS");
    text("source-badge", state.replay.mode ? "Recorded proposals · verified replay" : "Model-free · scripted / manual");
    renderObjectives();
    renderUnits();
    renderInspector();
    renderOrders();
    renderCommunications();
    renderEvents();
    renderDiagnostics();
    renderTimeline();
    drawWorld();
    controls();
  }
  function renderObjectives() {
    const container = $("objectives-list");
    container.replaceChildren();
    for (const objective of list(state.world.objectives)) {
      const card = el("div", "objective-card");
      const name = el("div", "objective-name");
      name.append(el("strong", "", objective.name), el("span", "objective-status " + objective.status, objective.status));
      card.append(name);
      const stale = objective.current === false;
      const work = objective.work_done === null || objective.work_done === undefined ? "?" : objective.work_done;
      const target = objective.work_required || 0;
      const teams = Number(objective.required_workers) > 1 ? " · " + objective.required_workers + " workers together" : "";
      card.append(el("p", "objective-meta", objective.kind + " · work " + work + "/" + target + teams));
      if (objective.deadline) card.append(el("p", "objective-meta", "Deadline tick " + objective.deadline));
      const needs = Object.entries(object(objective.requires));
      if (needs.length) {
        const supply = needs.map(([resource, required]) => {
          const actual = objective.supplied ? required : objective.inventory == null ? "?" : (objective.inventory[resource] || 0);
          return resource + " " + actual + "/" + required;
        });
        card.append(el("p", "objective-resource", supply.join(" · ")));
      }
      if (list(objective.prerequisites).length) {
        card.append(el("p", "objective-meta", "After: " + objective.prerequisites.join(", ")));
      }
      if (stale) card.append(el("p", "objective-meta", objective.observed_tick == null
        ? "Not yet observed" : "Last observed at tick " + objective.observed_tick));
      const track = el("div", "progress-track");
      const fill = el("div", "progress-fill" + (objective.status === "complete" ? " complete" : ""));
      fill.style.width = (objective.status === "complete" ? 100 : clamp(Number(work) / Math.max(1, target) * 100, 0, 100) || 0) + "%";
      track.append(fill); card.append(track);
      card.addEventListener("click", () => {
        inspection = { kind: "objective", id: objective.id };
        selectedCell = objective.position;
        if (["work", "deposit"].includes($("order-op").value)) $("order-target").value = objective.id;
        renderInspector(); drawWorld();
      });
      container.append(card);
    }
  }
  function renderUnits() {
    const container = $("unit-list");
    container.replaceChildren();
    const selector = $("order-unit");
    selector.replaceChildren();
    for (const unit of list(state.world.units)) {
      const option = el("option", "", unit.name + " · " + unit.role);
      option.value = unit.id;
      selector.append(option);
      const card = el("button", "unit-card" + (selectedUnit === unit.id ? " selected" : ""));
      card.style.setProperty("--role-color", roleColors[unit.role] || "#c3d3c6");
      card.setAttribute("aria-label", "Select " + unit.name);
      const info = el("div", "unit-info");
      info.append(el("strong", "", unit.name), el("small", "", unit.role + " · " + unit.status));
      const energy = el("span", "unit-energy", unit.energy + "/" + unit.max_energy);
      const track = el("span", "energy-track");
      const fill = el("i");
      fill.style.width = clamp(unit.energy / Math.max(1, unit.max_energy) * 100, 0, 100) + "%";
      track.append(fill); energy.append(track);
      card.append(el("span", "unit-symbol", roleGlyphs[unit.role] || "U"), info, energy);
      card.addEventListener("click", () => selectUnit(unit.id));
      container.append(card);
    }
    if (selectedUnit) selector.value = selectedUnit;
  }
  function selectUnit(id) {
    selectedUnit = id;
    inspection = { kind: "unit", id };
    renderUnits(); renderInspector(); drawWorld();
  }
  function pair(container, label, value) {
    const row = el("div", "inspector-pair");
    row.append(el("span", "", label), el("strong", "", value));
    container.append(row);
  }
  function resources(stock) {
    const entries = Object.entries(object(stock)).filter(([, amount]) => amount > 0);
    return entries.length ? entries.map(([key, amount]) => amount + " " + key).join(", ") : "None";
  }
  function renderInspector() {
    const container = $("inspector");
    if (!inspection && selectedUnit) inspection = { kind: "unit", id: selectedUnit };
    container.replaceChildren();
    let item = null;
    if (inspection?.kind === "unit") item = list(state.world.units).find(u => u.id === inspection.id);
    if (inspection?.kind === "objective") item = list(state.world.objectives).find(o => o.id === inspection.id);
    if (inspection?.kind === "cell") item = list(state.world.cells).find(c => c.x === inspection.x && c.y === inspection.y);
    if (!item) {
      empty(container, selectedCell ? "Unobserved terrain. The commander has no current facts about this cell." : "Click a unit, objective or terrain tile.");
      return;
    }
    const title = el("div", "inspector-title");
    const position = item.position || [item.x, item.y];
    title.append(el("strong", "", item.name || item.terrain), el("span", "", position.join(", ")));
    container.append(title);
    if (inspection.kind === "unit") {
      pair(container, "Role", item.role);
      pair(container, "Energy", item.energy + " / " + item.max_energy);
      pair(container, "Cargo", resources(item.cargo));
      pair(container, "Capacity", Object.values(object(item.cargo)).reduce((a, b) => a + Number(b), 0) + " / " + item.capacity);
      pair(container, "Status", item.status);
      if (item.order) pair(container, "Active order", item.order.op + (item.order.target_id ? " → " + item.order.target_id : item.order.target ? " → " + item.order.target.join(", ") : ""));
      pair(container, "Capabilities", list(item.capabilities).join(", "));
    } else if (inspection.kind === "objective") {
      pair(container, "Status", item.status);
      pair(container, "Requirements", resources(item.requires));
      pair(container, "Delivered", item.inventory == null ? "Not observed" : resources(item.inventory));
      pair(container, "Work", (item.work_done ?? "?") + " / " + item.work_required);
      pair(container, "Workers", item.required_workers);
      pair(container, "Required role", item.required_capability || "work");
      if (item.deadline) pair(container, "Deadline", "Tick " + item.deadline);
    } else {
      pair(container, "Move cost", item.move_cost);
      pair(container, "Passable", item.passable ? "Yes" : "No");
      pair(container, "Resources", resources(item.resources));
      pair(container, "Hazard", item.hazard);
    }
    if (item.current === false) container.append(el("p", "inspector-warning", item.observed_tick == null
      ? "Not yet observed. Local quantities remain unknown."
      : "Remembered observation from tick " + item.observed_tick + ". Conditions may have changed."));
  }
  function renderOrders() {
    const op = $("order-op").value;
    const hints = {
      move: "Choose one adjacent north, south, east or west tile. An active move can take several ticks.",
      gather: "Collect resources on the unit's current tile, within its remaining cargo capacity.",
      deposit: "Deliver carried resources to an objective on this or an adjacent tile.",
      transfer: "Transfer carried resources to a teammate on this or an adjacent tile.",
      work: "Work on an adjacent objective. Supplies, prerequisites and simultaneous workers may be required.",
      scout: "Scouts reveal a wider area for this observation; other roles cannot perform reconnaissance.",
      rest: "Recover energy. Cancel an active order first, or wait for it to finish.",
      wait: "Issue no new work. Any active order continues and environmental time advances.",
      cancel: "Cancel the unit's active order without inventing an outcome. Retained cargo is unchanged."
    };
    text("order-hint", hints[op] || "");
    $("move-fields").hidden = op !== "move";
    $("entity-fields").hidden = !["deposit", "work", "transfer"].includes(op);
    $("resource-fields").hidden = !["deposit", "gather", "transfer"].includes(op);
    $("target-x").max = state.world.width - 1;
    $("target-y").max = state.world.height - 1;
    const targets = op === "transfer" ? list(state.world.units) : list(state.world.objectives);
    const selector = $("order-target");
    const previous = selector.value;
    selector.replaceChildren();
    for (const target of targets) {
      const option = el("option", "", target.name);
      option.value = target.id;
      selector.append(option);
    }
    if (targets.some(target => target.id === previous)) selector.value = previous;
    const container = $("order-queue");
    container.replaceChildren();
    for (const [unitId, order] of queued) {
      const row = el("div", "queued-order");
      row.append(el("span", "", unitId + ": " + order.op + (order.target ? " " + order.target.join(",") : order.target_id ? " " + order.target_id : "")));
      const remove = el("button", "quiet", "×");
      remove.setAttribute("aria-label", "Remove order for " + unitId);
      remove.addEventListener("click", () => { queued.delete(unitId); renderOrders(); drawWorld(); controls(); });
      row.append(remove); container.append(row);
    }
    text("queued-count", queued.size + " QUEUED");
  }
  function queueOrder() {
    if (!state || state.replay.mode || state.done) return;
    pause();
    const unitId = $("order-unit").value;
    const op = $("order-op").value;
    if (!list(state.world.units).some(u => u.id === unitId)) return;
    const order = { unit_id: unitId, op };
    if (op === "move") {
      const x = Number($("target-x").value);
      const y = Number($("target-y").value);
      if (!Number.isInteger(x) || !Number.isInteger(y) || x < 0 || y < 0 || x >= state.world.width || y >= state.world.height) {
        showError("Choose a destination inside the map."); return;
      }
      const unit = list(state.world.units).find(u => u.id === unitId);
      if (Math.abs(unit.position[0] - x) + Math.abs(unit.position[1] - y) !== 1) {
        showError("Move one cardinal tile at a time: choose a tile directly beside the selected unit."); return;
      }
      order.target = [x, y];
    }
    if (["deposit", "work", "transfer"].includes(op)) order.target_id = $("order-target").value;
    if (["deposit", "gather", "transfer"].includes(op)) {
      order.resource = $("order-resource").value;
      order.amount = Number($("order-amount").value);
      if (!Number.isInteger(order.amount) || order.amount < 1 || order.amount > 8) {
        showError("Resource amount must be an integer from 1 to 8."); return;
      }
    }
    clearError();
    queued.set(unitId, order);
    renderOrders(); drawWorld(); controls();
  }
  async function dispatchOrders() {
    if (!state || !queued.size) return;
    pause();
    const generation = state.commander_observation.generation;
    const actions = [...queued.values()].map((order, index) => ({
      protocol: "ttt-worldlab-action-v1",
      id: "manual-" + generation + "-" + index,
      generation,
      ...order
    }));
    if (await mutate("/api/step", { mode: "manual", actions })) {
      queued.clear(); renderOrders(); drawWorld(); controls();
    }
  }
  function renderCommunications() {
    const container = $("communication-list");
    const messages = list(state.communications).slice(-8).reverse();
    if (!messages.length) { empty(container, "Run a commander step to hear the team's intent."); return; }
    container.replaceChildren();
    for (const message of messages) {
      const row = el("div", "communication");
      const content = el("div");
      content.append(el("p", "", message.text), el("small", "", message.intent + " · " + (message.source?.policy_id || "recorded proposal")));
      row.append(el("span", "communication-tick", String(message.tick).padStart(3, "0")), content);
      container.append(row);
    }
  }
  function renderEvents() {
    const container = $("event-list");
    const events = list(state.recent_events).slice(-70).reverse();
    if (!events.length) { empty(container, "Events appear as the world advances."); return; }
    container.replaceChildren();
    for (const event of events) {
      const row = el("div", "event");
      const kind = event.kind || event.type || "event";
      const colour = /fail|reject|exhaust|miss/.test(kind) ? " failure" : /complete|deliver|recover/.test(kind) ? " success" : "";
      const detail = { ...event };
      delete detail.id; delete detail.tick; delete detail.kind; delete detail.type;
      row.append(
        el("span", "event-tick", String(event.tick ?? "—").padStart(3, "0")),
        el("span", "event-kind" + colour, kind),
        el("span", "event-detail", JSON.stringify(detail))
      );
      container.append(row);
    }
  }
  function renderDiagnostics() {
    text("accepted-count", state.diagnostics.accepted);
    text("rejected-count", state.diagnostics.rejected);
    const source = state.last_decision?.source.kind || "scripted-control";
    text("decision-source", source === "manual" ? "Human operator" : source === "scripted-control" ? "Scripted control" : "Recorded proposal");
    text("memory-note", state.controller.memory_note);
    text("memory-data", pretty(state.controller.memory));
    text("observation-data", pretty(state.commander_observation));
    text("identity-data", pretty({
      source_revision: state.diagnostics.source_revision,
      scenario_hash: state.scenario.hash,
      observation_hash: state.diagnostics.observation_hash,
      authoritative_current_state_hash: state.diagnostics.authoritative_current_state_hash,
      replay_verification: state.replay.verification
    }));
    text("last-proposal", pretty({ proposal: state.last_decision, receipts: state.last_step?.results || [] }));
    $("replay-controls").hidden = !state.replay.mode;
    $("replay-cursor").max = state.replay.length;
    $("replay-cursor").value = state.replay.cursor;
    text("replay-position", state.replay.cursor + " / " + state.replay.length);
    text("replay-label", state.replay.mode ? "VERIFIED / READ-ONLY" : "LIVE RECORDING");
    text("record-note", state.replay.mode ? state.replay.origin : "Each tick records proposals and actual authority results.");
    $("map-outcome").hidden = !state.done;
    if (state.done) {
      text("outcome-title", state.success ? "The expedition succeeded." : "The expedition has ended.");
      text("outcome-copy", state.success
        ? "The authority confirms the objectives. Export this run to inspect every decision."
        : "Review failed objectives and the event ledger, then change the plan or scenario.");
    }
  }

  function canvasContext(canvas) {
    const rect = canvas.getBoundingClientRect();
    if (rect.width < 1 || rect.height < 1) return null;
    const ratio = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.round(rect.width * ratio);
    canvas.height = Math.round(rect.height * ratio);
    const ctx = canvas.getContext("2d");
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    return { ctx, width: rect.width, height: rect.height };
  }
  function terrainTexture(ctx, terrain, x, y, size) {
    ctx.strokeStyle = "#c8d5bf24";
    ctx.fillStyle = "#b6cfac25";
    ctx.lineWidth = 1;
    if (terrain === "forest") {
      for (let i = 0; i < 3; i++) {
        const tx = x + size * (.25 + (i % 2) * .42);
        const ty = y + size * (.28 + Math.floor(i / 2) * .4);
        ctx.beginPath(); ctx.moveTo(tx, ty - size * .12);
        ctx.lineTo(tx - size * .1, ty + size * .1); ctx.lineTo(tx + size * .1, ty + size * .1); ctx.fill();
      }
    } else if (terrain === "ridge") {
      ctx.beginPath(); ctx.moveTo(x + size * .14, y + size * .7);
      ctx.lineTo(x + size * .4, y + size * .22); ctx.lineTo(x + size * .58, y + size * .54);
      ctx.lineTo(x + size * .72, y + size * .36); ctx.lineTo(x + size * .9, y + size * .7); ctx.stroke();
    } else if (terrain === "water") {
      for (let i = 0; i < 2; i++) {
        ctx.beginPath(); ctx.moveTo(x + size * .16, y + size * (.35 + i * .3));
        ctx.quadraticCurveTo(x + size * .4, y + size * (.21 + i * .3), x + size * .6, y + size * (.35 + i * .3));
        ctx.lineTo(x + size * .85, y + size * (.35 + i * .3)); ctx.stroke();
      }
    } else if (terrain === "marsh") {
      for (let i = 0; i < 3; i++) {
        const px = x + size * (.24 + i * .22);
        ctx.beginPath(); ctx.moveTo(px, y + size * .7); ctx.lineTo(px - size * .03, y + size * .3);
        ctx.moveTo(px, y + size * .5); ctx.lineTo(px + size * .08, y + size * .37); ctx.stroke();
      }
    } else if (terrain === "ruins") {
      ctx.strokeRect(x + size * .18, y + size * .2, size * .32, size * .25);
      ctx.strokeRect(x + size * .45, y + size * .48, size * .35, size * .24);
    } else if (terrain === "bridge") {
      for (let i = 1; i < 5; i++) {
        ctx.beginPath(); ctx.moveTo(x + size * .12, y + size * i / 5); ctx.lineTo(x + size * .88, y + size * i / 5); ctx.stroke();
      }
    } else {
      ctx.fillRect(x + size * .25, y + size * .3, 2, 1);
      ctx.fillRect(x + size * .68, y + size * .69, 2, 1);
    }
  }
  function paintMap(canvas, world, authoring = false) {
    canvas.dataset.ready = "false";
    const context = canvasContext(canvas);
    if (!context) return null;
    const { ctx, width, height } = context;
    const columns = world.width || 1;
    const rows = world.height || 1;
    const size = Math.min((width - 46) / columns, (height - 44) / rows);
    ctx.fillStyle = "#09171b"; ctx.fillRect(0, 0, width, height);
    // Hidden or transiently narrow layouts can leave no room after the gutters.
    // Defer drawing and hit testing until a resize provides positive tile geometry.
    if (!Number.isFinite(size) || size < 1) return null;
    const ox = (width - columns * size) / 2;
    const oy = (height - rows * size) / 2;
    const cells = new Map(list(world.cells).map(cell => [cell.x + "," + cell.y, cell]));
    ctx.font = "8px " + getComputedStyle(document.documentElement).getPropertyValue("--mono");
    ctx.textAlign = "center"; ctx.textBaseline = "middle";
    for (let x = 0; x < columns; x++) {
      if (x % 2 === 0 || columns < 12) { ctx.fillStyle = "#55747b"; ctx.fillText(x, ox + (x + .5) * size, oy - 10); }
    }
    for (let y = 0; y < rows; y++) {
      if (y % 2 === 0 || rows < 10) { ctx.fillStyle = "#55747b"; ctx.fillText(y, ox - 12, oy + (y + .5) * size); }
      for (let x = 0; x < columns; x++) {
        const tile = cells.get(x + "," + y);
        const px = ox + x * size;
        const py = oy + y * size;
        if (!tile) {
          ctx.fillStyle = "#12252a"; ctx.fillRect(px + 1, py + 1, size - 2, size - 2);
          ctx.strokeStyle = "#20363d"; ctx.lineWidth = .7;
          ctx.beginPath(); ctx.moveTo(px + size * .36, py + size * .5); ctx.lineTo(px + size * .64, py + size * .5);
          ctx.moveTo(px + size * .5, py + size * .36); ctx.lineTo(px + size * .5, py + size * .64); ctx.stroke();
          continue;
        }
        ctx.globalAlpha = tile.current === false && !authoring ? .48 : 1;
        ctx.fillStyle = terrainColors[tile.terrain] || "#294647";
        ctx.fillRect(px + 1, py + 1, size - 2, size - 2);
        terrainTexture(ctx, tile.terrain, px, py, size);
        if (tile.hazard && tile.hazard !== "clear") {
          ctx.fillStyle = tile.hazard === "flood" ? "#3b9aba45" : tile.hazard === "storm" ? "#b4b9ce35" : "#df78544a";
          ctx.fillRect(px + 1, py + 1, size - 2, size - 2);
          ctx.strokeStyle = tile.hazard === "flood" ? "#7cbfd4" : "#ed967f";
          ctx.lineWidth = 1.2; ctx.strokeRect(px + 3, py + 3, size - 6, size - 6);
          if (size > 20) {
            ctx.fillStyle = "#f4d5b5"; ctx.font = "bold 9px monospace";
            ctx.fillText("!", px + size * .82, py + size * .23);
          }
        }
        const stocks = Object.entries(object(tile.resources)).filter(([, v]) => v > 0);
        stocks.slice(0, 3).forEach(([resource], i) => {
          ctx.fillStyle = resourceColors[resource] || "#d4dccc";
          ctx.beginPath(); ctx.arc(px + 6 + i * 5, py + size - 6, 1.8, 0, Math.PI * 2); ctx.fill();
        });
        ctx.globalAlpha = 1;
      }
    }
    for (const objective of list(world.objectives)) {
      const p = objective.position;
      if (!p) continue;
      const cx = ox + (p[0] + .5) * size;
      const cy = oy + (p[1] + .5) * size;
      const complete = objective.status === "complete";
      ctx.globalAlpha = objective.current === false && !authoring ? .6 : 1;
      ctx.strokeStyle = complete ? "#9cdbba" : objective.status === "failed" ? "#e99b82" : "#ecc883";
      ctx.fillStyle = "#10272ddd"; ctx.lineWidth = 1.5;
      const radius = Math.max(6, size * .2);
      ctx.beginPath(); ctx.moveTo(cx, cy - radius); ctx.lineTo(cx + radius, cy);
      ctx.lineTo(cx, cy + radius); ctx.lineTo(cx - radius, cy); ctx.closePath(); ctx.fill(); ctx.stroke();
      ctx.fillStyle = ctx.strokeStyle; ctx.font = "bold 9px monospace"; ctx.textAlign = "center";
      ctx.fillText(complete ? "✓" : (objective.kind || "O").slice(0, 1).toUpperCase(), cx, cy + .3);
      ctx.globalAlpha = 1;
    }
    if (!authoring) {
      for (const order of queued.values()) {
        if (!order.target) continue;
        const unit = list(world.units).find(u => u.id === order.unit_id);
        if (!unit) continue;
        const from = unit.position;
        const target = order.target;
        ctx.strokeStyle = "#a1dec0"; ctx.lineWidth = 1; ctx.setLineDash([3, 4]);
        ctx.beginPath(); ctx.moveTo(ox + (from[0] + .5) * size, oy + (from[1] + .5) * size);
        ctx.lineTo(ox + (target[0] + .5) * size, oy + (target[1] + .5) * size); ctx.stroke();
        ctx.setLineDash([]);
        ctx.strokeRect(ox + target[0] * size + 4, oy + target[1] * size + 4, size - 8, size - 8);
      }
      if (selectedCell) {
        ctx.strokeStyle = "#f0dca6"; ctx.lineWidth = 1.5;
        ctx.strokeRect(ox + selectedCell[0] * size + 1, oy + selectedCell[1] * size + 1, size - 2, size - 2);
      }
    }
    const byPosition = new Map();
    for (const unit of list(world.units)) {
      if (!unit.position) continue;
      const key = posKey(unit.position);
      if (!byPosition.has(key)) byPosition.set(key, []);
      byPosition.get(key).push(unit);
    }
    for (const units of byPosition.values()) {
      units.forEach((unit, index) => {
        const count = units.length;
        const offsetX = count > 1 ? (index % 2 === 0 ? -.18 : .18) : 0;
        const offsetY = count > 2 ? (index < 2 ? -.18 : .18) : 0;
        const cx = ox + (unit.position[0] + .5 + offsetX) * size;
        const cy = oy + (unit.position[1] + .5 + offsetY) * size;
        const radius = Math.min(12, size * (count > 1 ? .18 : .25));
        if (!authoring && unit.id === selectedUnit) {
          ctx.strokeStyle = "#dbedd9"; ctx.lineWidth = 1;
          ctx.beginPath(); ctx.arc(cx, cy, radius + 3, 0, Math.PI * 2); ctx.stroke();
        }
        ctx.fillStyle = "#0d2128"; ctx.strokeStyle = roleColors[unit.role] || "#c4d6ce"; ctx.lineWidth = 2;
        ctx.beginPath(); ctx.arc(cx, cy, radius, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
        ctx.fillStyle = ctx.strokeStyle; ctx.font = "bold " + Math.max(8, radius) + "px monospace";
        ctx.textAlign = "center"; ctx.textBaseline = "middle";
        ctx.fillText(roleGlyphs[unit.role] || "U", cx, cy + .3);
        if (unit.max_energy) {
          ctx.fillStyle = "#273b40"; ctx.fillRect(cx - radius, cy + radius + 4, radius * 2, 2);
          ctx.fillStyle = roleColors[unit.role] || "#c4d6ce";
          ctx.fillRect(cx - radius, cy + radius + 4, radius * 2 * clamp(unit.energy / unit.max_energy, 0, 1), 2);
        }
      });
    }
    canvas.dataset.ready = "true";
    return { ox, oy, size, width, height, columns, rows, cells };
  }
  function drawWorld() {
    if (!state) return;
    mapGeometry = paintMap($("world-map"), state.world);
  }
  function coordinateAt(event, canvas, geometry) {
    if (!geometry) return null;
    const rect = canvas.getBoundingClientRect();
    const x = Math.floor((event.clientX - rect.left - geometry.ox) / geometry.size);
    const y = Math.floor((event.clientY - rect.top - geometry.oy) / geometry.size);
    if (x < 0 || y < 0 || x >= geometry.columns || y >= geometry.rows) return null;
    return [x, y];
  }
  function mapClick(event) {
    if (!state) return;
    const position = coordinateAt(event, $("world-map"), mapGeometry);
    if (!position) return;
    selectedCell = position;
    text("map-coordinate", "FIELD / " + position.join(", "));
    const units = list(state.world.units).filter(u => posKey(u.position) === posKey(position));
    const objective = list(state.world.objectives).find(o => posKey(o.position) === posKey(position));
    if (units.length) {
      const selectedIndex = units.findIndex(u => u.id === selectedUnit);
      selectUnit(units[(selectedIndex + 1) % units.length].id);
    } else if (objective) {
      inspection = { kind: "objective", id: objective.id };
      if (["work", "deposit"].includes($("order-op").value)) $("order-target").value = objective.id;
    } else {
      inspection = { kind: "cell", x: position[0], y: position[1] };
    }
    if ($("order-op").value === "move") {
      $("target-x").value = position[0]; $("target-y").value = position[1];
    }
    renderInspector(); drawWorld();
  }
  function mapHover(event) {
    const p = coordinateAt(event, $("world-map"), mapGeometry);
    const tooltip = $("map-hover");
    if (!p || !state) { tooltip.hidden = true; return; }
    const cell = mapGeometry.cells.get(posKey(p));
    text("map-coordinate", "FIELD / " + p.join(", "));
    tooltip.textContent = p.join(", ") + " · " + (cell
      ? cell.terrain + (cell.hazard !== "clear" ? " / " + cell.hazard : "") + (cell.current === false ? " · remembered t" + cell.observed_tick : " · current")
      : "unobserved");
    const rect = $("world-map").getBoundingClientRect();
    tooltip.style.left = clamp(event.clientX - rect.left + 14, 5, rect.width - 235) + "px";
    tooltip.style.top = clamp(event.clientY - rect.top + 14, 5, rect.height - 40) + "px";
    tooltip.hidden = false;
  }
  function renderTimeline() {
    const context = canvasContext($("timeline"));
    if (!context || !state) return;
    const { ctx, width, height } = context;
    ctx.clearRect(0, 0, width, height);
    const frames = list(state.timeline);
    ctx.fillStyle = "#0c1b20"; ctx.fillRect(0, 0, width, height);
    const count = Math.max(40, frames.length);
    const step = width / count;
    frames.forEach((frame, index) => {
      const total = Math.max(1, frame.accepted + frame.rejected);
      const h = clamp(4 + total * 3, 5, height - 8);
      ctx.fillStyle = frame.rejected ? "#d78c75" : frame.accepted ? "#77ac96" : "#36545b";
      ctx.fillRect(index * step + .5, height - h - 3, Math.max(1, step - 1), h);
    });
    if (state.replay.mode) {
      const x = state.replay.cursor * step;
      ctx.strokeStyle = "#ecc67f"; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(x, 2); ctx.lineTo(x, height - 1); ctx.stroke();
    }
  }
  function downloadText(filename, value) {
    const blob = new Blob([value], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const anchor = el("a");
    anchor.href = url; anchor.download = filename;
    document.body.append(anchor); anchor.click(); anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  async function exportReplay() {
    try {
      const archive = await api("/api/replay");
      downloadText("worldlab-replay-" + state.scenario.id + ".json", JSON.stringify(archive));
    } catch (error) { showError(error); }
  }
  async function openReplay(file) {
    if (!file) return;
    pause();
    if (file.size > 16 * 1024 * 1024) { showError("Replay exceeds the 16 MiB archive limit."); return; }
    try {
      const raw = await file.text();
      if (await mutate("/api/replay/import", raw, { raw: true })) {
        queued.clear(); selectedCell = null; inspection = null;
        await mutate("/api/replay/seek", { cursor: 0 });
        setConfig(); render();
      }
    } catch (error) { showError(error); }
    $("replay-file").value = "";
  }
  function studioError(error) {
    text("studio-error", error instanceof Error ? error.message : error);
    $("studio-error").hidden = false;
  }
  function clearStudioError() {
    $("studio-error").hidden = true;
    text("studio-error", "");
  }
  function populateStudio() {
    $("studio-title").value = studio.title;
    $("studio-description").value = studio.description;
    $("studio-deadline").value = studio.max_ticks;
    $("studio-json").value = pretty(studio);
    rawDirty = false;
    drawStudio();
  }
  function drawStudio() {
    if (!studio || !$("studio-dialog").open) return;
    const world = {
      ...studio,
      cells: list(studio.cells).map(cell => ({ ...cell, x: cell.position[0], y: cell.position[1], current: true }))
    };
    studioGeometry = paintMap($("studio-map"), world, true);
  }
  async function openStudio() {
    pause();
    try {
      studio = await api("/api/scenario");
      clearStudioError();
      $("studio-dialog").showModal();
      populateStudio();
      window.requestAnimationFrame(drawStudio);
    } catch (error) { showError(error); }
  }
  async function validateStudio(raw) {
    const checked = await api("/api/scenario/validate", { body: { scenario: raw } });
    studio = checked.scenario;
    populateStudio();
    clearStudioError();
  }
  function studioFieldChange() {
    if (!studio) return;
    if (rawDirty) { studioError("Validate the JSON into the editor before changing form fields or painting."); return; }
    studio.title = $("studio-title").value;
    studio.description = $("studio-description").value;
    studio.max_ticks = Number($("studio-deadline").value);
    $("studio-json").value = pretty(studio);
    clearStudioError();
  }
  function paintStudio(event) {
    if (!studio) return;
    if (rawDirty) { studioError("Validate the JSON into the editor before painting."); return; }
    const p = coordinateAt(event, $("studio-map"), studioGeometry);
    if (!p) return;
    const cell = studio.cells.find(c => posKey(c.position) === posKey(p));
    if (!cell) return;
    cell.terrain = $("studio-terrain").value;
    const hazard = $("studio-hazard").value;
    if (hazard) cell.hazard = hazard;
    $("studio-json").value = pretty(studio);
    clearStudioError();
    drawStudio();
  }
  async function applyStudio() {
    if (busy || !studio) return;
    try {
      clearStudioError();
      const raw = $("studio-json").value;
      // Raw text reaches the server's duplicate-key and schema validators.
      const ok = await mutate("/api/scenario/apply", {
        scenario: raw,
        style: $("style-select").value
      });
      if (!ok) { studioError($("error-notice").textContent); return; }
      $("studio-dialog").close();
      queued.clear(); selectedCell = null; inspection = null;
      const old = $("scenario-select").querySelector('option[data-custom="true"]');
      if (old) old.remove();
      setConfig(); render();
    } catch (error) { studioError(error); }
  }
  function connect() {
    $("play-button").addEventListener("click", togglePlay);
    $("step-button").addEventListener("click", () => { pause(); void advance(); });
    $("wait-button").addEventListener("click", () => { pause(); void mutate("/api/step", { mode: "manual", actions: [] }); });
    $("reset-button").addEventListener("click", () => { void resetWorld().catch(showError); });
    $("preset-reload").addEventListener("click", () => { void resetWorld(true).catch(showError); });
    $("scenario-select").addEventListener("change", controls);
    $("style-select").addEventListener("change", styleDescription);
    $("view-commander").addEventListener("click", () => { void setView("commander"); });
    $("view-observer").addEventListener("click", () => { void setView("observer"); });
    $("world-map").addEventListener("click", mapClick);
    $("world-map").addEventListener("mousemove", mapHover);
    $("world-map").addEventListener("mouseleave", () => { $("map-hover").hidden = true; });
    $("order-unit").addEventListener("change", () => selectUnit($("order-unit").value));
    $("order-op").addEventListener("change", () => { if (state) renderOrders(); });
    $("queue-button").addEventListener("click", queueOrder);
    $("orders-submit").addEventListener("click", () => { void dispatchOrders(); });
    $("orders-clear").addEventListener("click", () => { queued.clear(); renderOrders(); drawWorld(); controls(); });
    $("replay-export").addEventListener("click", () => { void exportReplay(); });
    $("replay-import").addEventListener("click", () => { pause(); $("replay-file").click(); });
    $("replay-file").addEventListener("change", () => { void openReplay($("replay-file").files[0]); });
    $("replay-cursor").addEventListener("change", () => { pause(); void mutate("/api/replay/seek", { cursor: Number($("replay-cursor").value) }); });
    $("replay-start").addEventListener("click", () => { pause(); void mutate("/api/replay/seek", { cursor: 0 }); });
    $("timeline").addEventListener("click", event => {
      if (!state?.replay.mode) return;
      pause();
      const rect = $("timeline").getBoundingClientRect();
      const cursor = clamp(Math.round((event.clientX - rect.left) / rect.width * Math.max(40, state.replay.length)), 0, state.replay.length);
      void mutate("/api/replay/seek", { cursor });
    });
    $("studio-open").addEventListener("click", () => { void openStudio(); });
    $("studio-close").addEventListener("click", () => $("studio-dialog").close());
    $("studio-apply").addEventListener("click", () => { void applyStudio(); });
    $("studio-map").addEventListener("click", paintStudio);
    for (const id of ["studio-title", "studio-description", "studio-deadline"]) {
      $(id).addEventListener("input", studioFieldChange);
    }
    $("studio-json").addEventListener("input", () => { rawDirty = true; });
    $("studio-sync").addEventListener("click", () => { void validateStudio($("studio-json").value).catch(studioError); });
    $("studio-export").addEventListener("click", () => downloadText("worldlab-scenario.json", $("studio-json").value));
    $("studio-import").addEventListener("click", () => $("scenario-file").click());
    $("scenario-file").addEventListener("change", async () => {
      const file = $("scenario-file").files[0];
      if (!file) return;
      if (file.size > 256 * 1024) { studioError("Scenario exceeds the 256 KiB document limit."); return; }
      try { await validateStudio(await file.text()); }
      catch (error) { studioError(error); }
      $("scenario-file").value = "";
    });
    $("help-open").addEventListener("click", () => { pause(); $("help-dialog").showModal(); });
    $("help-close").addEventListener("click", () => $("help-dialog").close());
    document.addEventListener("keydown", event => {
      if (event.target instanceof Element && event.target.closest("input,textarea,select,button,summary")) return;
      if ($("studio-dialog").open || $("help-dialog").open) return;
      if (event.code === "Space") { event.preventDefault(); togglePlay(); }
      if (event.key === ".") { event.preventDefault(); pause(); void advance(); }
      if (event.key === "Escape") { pause(); queued.clear(); if (state) { renderOrders(); drawWorld(); } }
    });
    window.addEventListener("resize", () => { drawWorld(); renderTimeline(); drawStudio(); });
    document.addEventListener("visibilitychange", () => { if (document.hidden) pause(); });
    window.addEventListener("pagehide", pause);
  }
  async function init() {
    connect();
    controls();
    try {
      const catalog = await api("/api/catalog");
      catalogue = list(catalog.scenarios);
      $("scenario-select").replaceChildren();
      for (const scenario of catalogue) {
        const option = el("option", "", scenario.title);
        option.value = scenario.id;
        $("scenario-select").append(option);
      }
      await refresh();
      setConfig();
    } catch (error) { showError(error); }
  }
  void init();
})();
