const api = "hostwatch/maintenance/";

const template = document.createElement("template");
template.innerHTML = `
<style>
:host {
  color-scheme: light;
  --ha-default-bg: #fafafa;
  --ha-default-card: #ffffff;
  --ha-default-line: rgba(0, 0, 0, .12);
  --ha-default-text: #212121;
  --ha-default-muted: #727272;
  --ha-default-primary: #03a9f4;
  --ha-default-danger: #db4437;
  --ha-default-hover: rgba(3, 169, 244, .08);
  --ha-default-field: #f5f5f5;
  --ha-dark-bg: #111111;
  --ha-dark-card: #1c1c1c;
  --ha-dark-line: rgba(255, 255, 255, .12);
  --ha-dark-text: #e1e1e1;
  --ha-dark-muted: #9e9e9e;
  --ha-dark-primary: #03a9f4;
  --ha-dark-danger: #ff6f60;
  --ha-dark-hover: rgba(3, 169, 244, .14);
  --ha-dark-field: #242424;
  --bg: var(--primary-background-color, var(--ha-default-bg));
  --panel: var(--card-background-color, var(--ha-default-card));
  --line: var(--divider-color, var(--ha-default-line));
  --text: var(--primary-text-color, var(--ha-default-text));
  --muted: var(--secondary-text-color, var(--ha-default-muted));
  --accent: var(--primary-color, var(--ha-default-primary));
  --danger: var(--error-color, var(--ha-default-danger));
  --button-bg: color-mix(in srgb, var(--accent) 10%, var(--panel));
  --button-border: color-mix(in srgb, var(--accent) 38%, var(--line));
  --button-hover: var(--ha-default-hover);
  --input-bg: var(--input-fill-color, var(--ha-default-field));
  --shadow: rgba(0, 0, 0, .12);
  --terminal-bg: #080b0f;
  --terminal-line: #313244;
  --terminal-text: #cdd6f4;
}
@media (prefers-color-scheme: dark) {
  :host {
    color-scheme: dark;
    --bg: var(--primary-background-color, var(--ha-dark-bg));
    --panel: var(--card-background-color, var(--ha-dark-card));
    --line: var(--divider-color, var(--ha-dark-line));
    --text: var(--primary-text-color, var(--ha-dark-text));
    --muted: var(--secondary-text-color, var(--ha-dark-muted));
    --accent: var(--primary-color, var(--ha-dark-primary));
    --danger: var(--error-color, var(--ha-dark-danger));
    --button-bg: color-mix(in srgb, var(--accent) 14%, var(--panel));
    --button-border: color-mix(in srgb, var(--accent) 44%, var(--line));
    --button-hover: var(--ha-dark-hover);
    --input-bg: var(--input-fill-color, var(--ha-dark-field));
    --shadow: rgba(0, 0, 0, .32);
  }
}
:host {
  display: block;
  min-height: 100%;
  font-family: var(--paper-font-body1_-_font-family, Roboto, "Noto Sans", sans-serif);
  font-size: 14px;
  background: var(--bg);
  color: var(--text);
}
main {
  max-width: 1100px;
  margin: 0 auto;
  padding: 24px;
}
header {
  border-bottom: 1px solid var(--line);
  margin-bottom: 16px;
  padding-bottom: 16px;
}
h1 {
  font-size: 24px;
  font-weight: 400;
  line-height: 32px;
  margin: 0 0 4px;
}
h2 {
  font-size: 20px;
  font-weight: 400;
  line-height: 28px;
  margin: 0 0 12px;
}
.muted { color: var(--muted); }
.grid {
  display: grid;
  grid-template-columns: minmax(240px, 320px) minmax(0, 1fr);
  gap: 1rem;
}
.card {
  min-width: 0;
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 16px;
  box-shadow: 0 2px 6px var(--shadow);
}
button {
  width: 100%;
  border: 1px solid var(--button-border);
  border-radius: 4px;
  background: var(--button-bg);
  color: var(--text);
  cursor: pointer;
  font: inherit;
  min-height: 40px;
  margin: 4px 0;
  padding: 0 16px;
  text-align: left;
  transition: background-color .12s ease, border-color .12s ease, color .12s ease;
}
button:hover { background: color-mix(in srgb, var(--accent) 16%, var(--panel)); border-color: var(--accent); color: var(--accent); }
button.danger {
  border-color: color-mix(in srgb, var(--danger) 54%, var(--line));
  box-shadow: inset 3px 0 0 var(--danger);
}
button.danger:hover {
  background: color-mix(in srgb, var(--danger) 6%, var(--panel));
  border-color: var(--danger);
  color: var(--danger);
}
button:disabled { cursor: not-allowed; opacity: .45; }
.command-section {
  border-top: 1px solid var(--line);
  margin-top: 1rem;
  padding-top: .9rem;
}
.command-section:first-child {
  border-top: 0;
  margin-top: 0;
  padding-top: 0;
}
.command-section h3 {
  color: var(--muted);
  font-size: 13px;
  font-weight: 500;
  letter-spacing: .04em;
  margin: 4px 0 8px;
  text-transform: uppercase;
}
.command-input {
  display: grid;
  gap: .45rem;
  margin: .45rem 0 .8rem;
}
label {
  color: var(--muted);
  font-size: 12px;
}
select {
  width: 100%;
  border: 1px solid var(--line);
  border-radius: 4px;
  background: var(--input-bg);
  color: var(--text);
  font: inherit;
  min-height: 40px;
  padding: 0 12px;
}
pre {
  min-height: 420px;
  max-height: 70vh;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
  background: var(--terminal-bg);
  border: 1px solid var(--terminal-line);
  border-radius: 16px;
  color: var(--terminal-text);
  padding: 1rem;
  line-height: 1.45;
}
.run {
  border-bottom: 1px solid var(--line);
  cursor: pointer;
  padding: .7rem 0;
}
.run:last-child { border-bottom: 0; }
.status-running, .status-queued { color: var(--accent); }
.status-error { color: var(--danger); }
@media (max-width: 760px) {
  main { padding: 1rem; }
  .grid { grid-template-columns: 1fr; }
}
[hidden] { display: none !important; }
.node-select { max-width: 360px; margin: 6px 0 12px; }
#runs button { background: transparent; border-color: transparent; padding: 6px; }
#runs button[aria-pressed="true"] { border-color: var(--button-border); }
#error { color: var(--danger); }
</style>
<ha-top-app-bar-fixed>
  <ha-menu-button slot="navigationIcon"></ha-menu-button>
  <div slot="title">HostWatch</div>
  <main>
    <header>
      <label id="nodeLabel" for="nodes">Node</label>
      <select id="nodes" class="node-select"></select>
      <div id="status" class="muted" role="status">Loading...</div>
      <p id="error" role="alert" hidden></p>
    </header>
    <div id="details" class="grid" hidden>
      <section class="card">
        <h2 id="commandsTitle">Commands</h2>
        <div id="commands"></div>
        <p id="hint" class="muted"></p>
        <h2 id="runsTitle">Runs</h2>
        <div id="runs"></div>
      </section>
      <section class="card">
        <h2 id="outputTitle">Output</h2>
        <pre id="output"></pre>
      </section>
    </div>
  </main>
</ha-top-app-bar-fixed>`;

class HostWatchMaintenancePanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" }).append(template.content.cloneNode(true));
    this.generation = 0;
    this.texts = {};
    this.el("nodes").addEventListener("change", ({target}) => {
      const path = `/hostwatch-maintenance${target.value ? "/" + encodeURIComponent(target.value) : ""}`;
      history.pushState(null, "", path);
      window.dispatchEvent(new CustomEvent("location-changed", {detail: {replace: false}}));
    });
  }

  el(id) {
    return this.shadowRoot.getElementById(id);
  }

  set hass(hass) {
    this._hass = hass;
    this.shadowRoot.querySelector("ha-menu-button").hass = hass;
    this.sync();
  }

  set route(route) {
    this._route = route;
    this.sync();
  }

  set narrow(narrow) {
    this.shadowRoot.querySelector("ha-menu-button").narrow = narrow;
  }

  connectedCallback() {
    this.sync();
  }

  disconnectedCallback() {
    this.reset();
  }

  sync() {
    if (!this.isConnected || !this._hass || !this._route) return;
    if (!this._hass.user?.is_admin) {
      this.reset();
      this.el("status").textContent = this.t("admin_required", "Administrator access required.");
      return;
    }
    const language = this._hass.locale?.language ?? this._hass.language ?? "en";
    const path = this._route.path ?? "";
    if (path === this.path && language === this.language) return;
    this.reset();
    this.path = path;
    this.language = language;
    let nodeId;
    try {
      nodeId = decodeURIComponent(path.split("/").filter(Boolean)[0] ?? "");
    } catch {
      this.el("status").textContent = "Invalid node URL.";
      return;
    }
    const generation = this.generation;
    this.open(nodeId, language, generation).catch((err) => this.showError(err, generation));
  }

  reset() {
    this.generation += 1;
    this.path = undefined;
    this.unsubscribe?.();
    this.unsubscribe = undefined;
    clearTimeout(this.timer);
    this.state = null;
    this.expiresAt = 0;
    this.pendingRefresh = null;
    this.refreshAgain = false;
    this.selectedRunId = null;
    this.requestedOutputs = new Set();
    this.el("details").hidden = true;
    this.el("nodes").replaceChildren();
    this.el("output").textContent = "";
    this.el("status").textContent = "Loading...";
    this.el("error").hidden = true;
  }

  async open(nodeId, language, generation) {
    const [nodes, texts] = await Promise.all([
      this.call("nodes"),
      this.call("translations", {language}),
    ]);
    if (generation !== this.generation) return;
    this.texts = texts;
    this.el("nodeLabel").textContent = this.t("node_label");
    const selector = this.el("nodes");
    const placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = this.t("choose_node");
    selector.replaceChildren(placeholder);
    for (const node of nodes) {
      const option = document.createElement("option");
      option.value = node.id;
      option.textContent = node.name;
      selector.append(option);
    }
    if (!nodeId) {
      this.el("status").textContent = this.t(nodes.length ? "choose_node" : "no_nodes");
      return;
    }
    if (!nodes.some(({id}) => id === nodeId)) {
      this.el("status").textContent = this.t("not_found");
      return;
    }
    selector.value = nodeId;
    for (const [id, key] of Object.entries({
      commandsTitle: "commands_title", hint: "hint", runsTitle: "runs_title", outputTitle: "output_title",
    })) this.el(id).textContent = this.t(key);
    const unsubscribe = await this._hass.connection.subscribeMessage(
      () => this.refresh(nodeId, generation),
      {type: api + "subscribe", node_id: nodeId},
    );
    if (generation !== this.generation) {
      unsubscribe();
      return;
    }
    this.unsubscribe = unsubscribe;
    this.refresh(nodeId, generation);
  }

  call(action, fields = {}) {
    return this._hass.callWS({type: api + action, ...fields});
  }

  t(key, fallback = key, ...args) {
    return (this.texts[key] ?? fallback).replace(/\{\{(\d+)\}\}/g, (match, index) => args[index] ?? match);
  }

  refresh(nodeId, generation) {
    if (generation !== this.generation) return;
    if (this.pendingRefresh) {
      this.refreshAgain = true;
      return;
    }
    this.pendingRefresh = this.call("state", {node_id: nodeId}).then((state) => {
      if (generation !== this.generation) return;
      this.state = state;
      const expires = Date.parse(state.maintenance.enabled_until) - Date.parse(state.server_time);
      this.expiresAt = state.maintenance.enabled && Number.isFinite(expires) ? performance.now() + expires : 0;
      this.el("details").hidden = false;
      this.el("error").hidden = true;
      this.render(nodeId, generation);
    }).catch((err) => {
      if (generation !== this.generation) return;
      this.state = null;
      this.el("details").hidden = true;
      this.el("output").textContent = "";
      this.showError(err, generation);
    }).finally(() => {
      if (generation !== this.generation) return;
      this.pendingRefresh = null;
      if (this.refreshAgain) {
        this.refreshAgain = false;
        this.refresh(nodeId, generation);
        return;
      }
      clearTimeout(this.timer);
      const remaining = this.expiresAt - performance.now();
      this.timer = setTimeout(() => {
        if (generation !== this.generation) return;
        if (!this.maintenanceActive()) {
          this.el("output").textContent = this.t("maintenance_required");
          for (const control of this.el("commands").querySelectorAll("button, select")) control.disabled = true;
        }
        this.refresh(nodeId, generation);
      }, Math.min(this.state?.runs.some((run) => ["queued", "running"].includes(run.status)) ? 2000 : 15000,
        remaining > 0 ? Math.max(100, remaining) : Infinity));
    });
  }

  maintenanceActive() {
    return Boolean(this.state?.maintenance.enabled && performance.now() < this.expiresAt);
  }

  render(nodeId, generation) {
    const state = this.state;
    const enabled = this.maintenanceActive();
    const until = enabled ? new Date(state.maintenance.enabled_until).toLocaleString() : this.t("not_active");
    this.el("status").textContent = this.t("status", "Node: {{0}} | Online: {{1}} | Maintenance until: {{2}}",
      state.node.name, this.t(state.node.online ? "online_yes" : "online_no"), until);
    // Keep an in-progress selection intact during background refreshes.
    const selections = new Map(Array.from(this.el("commands").querySelectorAll("select"),
      (select) => [select.dataset.command, select.value]));
    const commandRoot = this.el("commands");
    commandRoot.replaceChildren();
    const sections = new Map();
    for (const command of state.commands) {
      if (!sections.has(command.section)) {
        const section = document.createElement("div");
        section.className = "command-section";
        const title = document.createElement("h3");
        title.textContent = this.t(state.sections[command.section]?.label_key ?? command.section);
        section.append(title);
        sections.set(command.section, section);
        commandRoot.append(section);
      }
      const section = sections.get(command.section);
      const button = document.createElement("button");
      button.textContent = this.t(command.label_key);
      button.className = command.critical ? "danger" : "";
      button.disabled = !enabled;
      let select;
      if (command.input) {
        const wrapper = document.createElement("div");
        wrapper.className = "command-input";
        const label = document.createElement("label");
        label.textContent = this.t(command.input.label_key);
        select = document.createElement("select");
        select.id = `input-${command.type}`;
        label.htmlFor = select.id;
        select.dataset.command = command.type;
        select.disabled = !enabled;
        for (const option of command.input.options) {
          const element = document.createElement("option");
          element.value = option.value;
          element.textContent = this.t(option.label_key);
          select.append(element);
        }
        const bootloader = state.metrics.bootloader;
        const eeprom = bootloader?.eeprom_config;
        const initial = selections.get(command.type) ?? (command.type === "set_eeprom_track"
          ? eeprom?.track ?? bootloader?.track ?? "default" : eeprom?.flashrom ?? "0");
        if ([...select.options].some(({value}) => value === String(initial))) select.value = String(initial);
        wrapper.append(label, select, button);
        section.append(wrapper);
      } else {
        section.append(button);
      }
      button.onclick = () => this.runCommand(nodeId, command, select?.value, generation);
    }
    if (!state.runs.some((run) => run.id === this.selectedRunId)) this.selectedRunId = state.runs[0]?.id;
    const runs = this.el("runs");
    runs.replaceChildren();
    for (const run of state.runs) {
      const row = document.createElement("button");
      const title = document.createElement("strong");
      title.textContent = this.t(state.commands.find(({type}) => type === run.command_type)?.label_key ?? run.command_type);
      const status = document.createElement("span");
      status.className = ["queued", "running", "error"].includes(run.status) ? `status-${run.status}` : "muted";
      status.textContent = `${run.status} · ${new Date(run.created_at).toLocaleString()}`;
      row.append(title, document.createElement("br"), status);
      row.setAttribute("aria-pressed", String(run.id === this.selectedRunId));
      row.onclick = () => {
        this.selectedRunId = run.id;
        runs.querySelector('[aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
        row.setAttribute("aria-pressed", "true");
        this.renderOutput(nodeId, generation);
      };
      runs.append(row);
    }
    this.renderOutput(nodeId, generation);
  }

  renderOutput(nodeId, generation) {
    const output = this.el("output");
    if (!this.maintenanceActive()) {
      this.requestedOutputs.clear();
      output.textContent = this.t("maintenance_required");
      return;
    }
    const run = this.state.runs.find(({id}) => id === this.selectedRunId);
    if (!run) {
      output.textContent = this.t("no_command");
      return;
    }
    if (typeof run.output !== "string") {
      output.textContent = this.t("output_requested");
      if (this.requestedOutputs.has(run.id)) return;
      this.requestedOutputs.add(run.id);
      this.call("output", {node_id: nodeId, run_id: run.id}).then((result) => {
        if (generation === this.generation && result.status === "available") this.refresh(nodeId, generation);
      }).catch((err) => {
        if (generation !== this.generation) return;
        if (err?.code === "maintenance_mode_required") {
          this.expiresAt = 0;
          output.textContent = this.t("maintenance_required");
          this.refresh(nodeId, generation);
        } else {
          this.showError(err, generation);
        }
      });
      return;
    }
    const text = `[${run.status}] ${run.command_type}\nstarted: ${run.created_at}\nfinished: ${run.finished_at || "-"}\nreturncode: ${run.returncode ?? "-"}\n\n${run.output}`;
    if (output.textContent !== text) {
      output.textContent = text;
      output.scrollTop = output.scrollHeight;
    }
  }

  async runCommand(nodeId, command, value, generation) {
    if (!this.maintenanceActive() || this.sending) return;
    const fields = {node_id: nodeId, command_type: command.type};
    if (command.input) fields.params = {[command.input.name]: value};
    if (command.critical) {
      const question = command.confirmation_key
        ? this.t(command.confirmation_key, command.confirmation_key, this.state.node.name)
        : this.t("confirm_generic", "Run {{0}} on {{1}}?", this.t(command.label_key), this.state.node.name);
      if (!window.confirm(question)) return;
      fields.confirmation = command.type;
    }
    this.sending = true;
    try {
      const result = await this.call("command", fields);
      if (generation !== this.generation) return;
      this.selectedRunId = result.run.id;
      this.refresh(nodeId, generation);
    } catch (err) {
      this.showError(err, generation);
    } finally {
      this.sending = false;
    }
  }

  showError(err, generation) {
    if (generation !== this.generation) return;
    const error = this.el("error");
    error.textContent = this.t(err?.code, err?.message || this.t("command_failed", "Request failed"));
    error.hidden = false;
  }
}

customElements.define("hostwatch-maintenance-panel", HostWatchMaintenancePanel);
