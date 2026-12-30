const domain = "ha_google_home_bridge";
const stepTitles = {
  device: "Select a bridge test switch",
  test: "Test ON and OFF in Home Assistant",
  exposure: "Expose the selected proxy",
  connection: "Link the account in Google Home",
  discovery: "Confirm discovery in Google Home",
  control: "Confirm a command from Google Home",
  feedback: "Confirm state feedback in Google Home"
};
const confirmations = {
  connection: "I linked this provider in the Google Home app.",
  discovery: "I can see this exact proxy in Google Home.",
  control: "A command from Google Home changed this proxy's source in Home Assistant.",
  feedback: "I changed the source directly in Home Assistant and saw the new state in Google Home."
};
const manualGuide = "https://www.home-assistant.io/integrations/google_assistant/";
const linkGuide = "https://support.nabucasa.com/hc/en-us/articles/25619376817053-Google-Assistant";

class BridgePanel extends HTMLElement {
  set hass(connection) {
    this.connection = connection;
    if (!this.loaded) {
      this.loaded = true;
      this.refresh();
    }
  }

  element(tag, label, parent) {
    const element = document.createElement(tag);
    element.textContent = label;
    parent.append(element);
    return element;
  }

  link(label, href, parent) {
    const link = this.element("a", label, parent);
    link.href = href;
    return link;
  }

  button(label, action, parent) {
    const button = this.element("button", label, parent);
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        await action();
      } catch (error) {
        this.element("p", error.message || String(error), parent).setAttribute("role", "alert");
      } finally {
        button.disabled = false;
      }
    });
    return button;
  }

  async refresh() {
    try {
      this.data = await this.connection.callWS({type: domain + "/status"});
      this.linkExposureEditable = this.data.draft.link_editable;
      this.exposed = {};
      if (this.linkExposureEditable) {
        try {
          const exposure = await this.connection.callWS({type: "homeassistant/expose_entity/list"});
          this.exposed = exposure.exposed_entities || {};
        } catch {
          this.linkExposureEditable = false;
        }
      }
      this.render();
    } catch (error) {
      this.textContent = error.message || String(error);
    }
  }

  async save(action, fields = {}) {
    await this.connection.callWS({type: domain + "/save_onboarding", action, ...fields});
    await this.refresh();
  }

  manualSetup(parent, selected) {
    const storageKey = domain + ":manual:" + selected.key;
    let draft;
    try {
      draft = JSON.parse(sessionStorage.getItem(storageKey) || "{}");
    } catch {
      draft = {};
    }
    const save = (values) => {
      draft = {...draft, ...values};
      sessionStorage.setItem(storageKey, JSON.stringify(draft));
    };
    const card = this.element("section", "", parent);
    card.className = "ghb-card";
    const rerender = (values) => {
      save(values);
      this.render();
    };
    if (this.data.draft.selected_exposed) {
      this.element("p", "Ready. Home Assistant exposes " + selected.entity_id + ".", card);
      return;
    }
    if (draft.restart) {
      this.element("h3", "Restart to load Google Home configuration", card);
      this.element("p", "The wizard saved the configuration. After restart, reopen this panel and continue.", card);
      this.button("Restart Home Assistant", async () => {
        if (!window.confirm("Restart Home Assistant now?")) return;
        await this.connection.callService("homeassistant", "restart");
      }, card);
      this.button("Check again", () => this.refresh(), card);
      return;
    }
    const applyExposure = async (values = {}) => {
      const response = await this.connection.fetchWithAuth("/api/ha_google_home_bridge/manual_exposure", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({confirm: true, ...values})
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.message || "Could not apply the configuration.");
      save({restart: result.restart_needed});
      await this.refresh();
    };
    if (this.data.manual_available) {
      this.element("h3", "Use your existing Google Home configuration", card);
      this.element("p", "Add only " + selected.entity_id + " to Google Home. The wizard backs up your YAML and keeps your project and credentials.", card);
      this.button("Expose this switch", async () => {
        if (window.confirm("Back up Home Assistant YAML and expose " + selected.entity_id + "?")) await applyExposure();
      }, card);
      return;
    }
    const stage = Number.isInteger(draft.stage) ? Math.max(0, Math.min(draft.stage, 3)) : 0;
    const announce = (title) => this.element("h3", (stage + 1) + " / 4 · " + title, card);
    const consoleUrl = "https://console.home.google.com/";
    if (stage === 0) {
      announce("Choose or create a Google project");
      this.element("p", "Open your existing project, or choose Create a project. Copy the Project ID from inside the project.", card);
      this.link("Open Google Home Developer Console", consoleUrl, card).target = "_blank";
      const projectLabel = this.element("label", "Google Project ID", card);
      const project = this.element("input", "", projectLabel);
      project.placeholder = "your-google-project-id";
      project.value = draft.project || "";
      const originLabel = this.element("label", "Public Home Assistant HTTPS address", card);
      const origin = this.element("input", "", originLabel);
      origin.placeholder = "https://your-ha.example";
      origin.value = draft.origin || "";
      this.element("p", "Google must be able to reach this address from outside your home network.", card);
      this.link("Home Assistant remote access options", "https://www.home-assistant.io/docs/configuration/remote/", card).target = "_blank";
      this.button("Next: connect Google to HA", () => {
      let url;
      try {
        url = new URL(origin.value.trim());
      } catch {
        throw new Error("Enter a valid public HTTPS origin.");
      }
      if (url.protocol !== "https:" || url.username || url.password || url.pathname !== "/" ||
          url.search || url.hash || !/^[a-z][a-z0-9-]{4,28}[a-z0-9]$/.test(project.value.trim())) {
        throw new Error("Use an HTTPS origin and the Google project ID, without a path or credentials.");
      }
      rerender({stage: 1, project: project.value.trim(), origin: url.origin});
      }, card);
    } else if (stage === 1) {
      announce("Set up Cloud-to-cloud");
      this.link("Open this project", consoleUrl + "projects/" + encodeURIComponent(draft.project), card).target = "_blank";
      this.element("p", "Add a Cloud-to-cloud integration. Select Switch as a device type, upload a 144 × 144 px icon, then fill in Account Linking.", card);
      const values = [
        ["OAuth client ID", "https://oauth-redirect.googleusercontent.com/r/" + draft.project],
        ["Authorization URL", draft.origin + "/auth/authorize"],
        ["Token URL", draft.origin + "/auth/token"],
        ["Cloud fulfillment URL", draft.origin + "/api/google_assistant"]
      ];
      for (const [label, value] of values) {
        const row = this.element("div", "", card);
        this.element("strong", label, row);
        this.element("code", value, row);
        if (navigator.clipboard) this.button("Copy " + label, () => navigator.clipboard.writeText(value), row);
      }
      this.element("p", "Use a Console-only client secret with letters and numbers. Add email and name as separate scopes. Leave HTTP Basic authentication, App Flip and local fulfillment off. Save as Draft.", card);
      this.button("Saved in Google", () => rerender({stage: 2}), card);
    } else if (stage === 2) {
      announce("Enable HomeGraph and get a key");
      const query = "?project=" + encodeURIComponent(draft.project);
      const list = this.element("ol", "", card);
      let item = this.element("li", "Confirm the selected project, then click Enable. ", list);
      this.link("HomeGraph API", "https://console.cloud.google.com/apis/library/homegraph.googleapis.com" + query, item).target = "_blank";
      item = this.element("li", "Create a service account. Use the Service Account Token Creator role per the Home Assistant setup guide. ", list);
      this.link("Service accounts", "https://console.cloud.google.com/iam-admin/serviceaccounts" + query, item).target = "_blank";
      this.element("li", "Open the account → Keys → Add key → Create new key → JSON. Keep the downloaded file for the next step.", list);
      this.button("I have the JSON key", () => rerender({stage: 3}), card);
    } else {
      announce("Apply Home Assistant configuration");
      this.element("p", "The wizard backs up configuration.yaml, stores the key locally, enables Report State and exposes only " + selected.entity_id + ".", card);
      const keyLabel = this.element("label", "Google service account JSON", card);
      const file = this.element("input", "", keyLabel);
      file.type = "file";
      file.accept = ".json,application/json";
      this.button("Apply configuration", async () => {
        if (!window.isSecureContext) throw new Error("Open Home Assistant over HTTPS before uploading the Google key.");
        const keyFile = file.files?.[0];
        if (!keyFile || keyFile.size > 12000) throw new Error("Choose the downloaded Google service account JSON file.");
        if (!window.confirm("Back up configuration.yaml and enable Google Home for " + selected.entity_id + "?")) return;
        let key;
        try {
          key = JSON.parse(await keyFile.text());
        } catch {
          throw new Error("The selected key file is not valid JSON.");
        }
        await applyExposure({project: draft.project, key});
      }, card);
    }
    if (stage > 0) this.button("Back a setup step", () => rerender({stage: stage - 1}), card);
  }

  async test(device, command) {
    if (!window.confirm("Run the configured action for " + device.name + "?")) return;
    const result = await this.connection.callWS({type: domain + "/test_device", key: device.key, command});
    await this.refresh();
    const message = "State after test: " + result.state + (result.verified ? " · transition verified" : " · no matching transition");
    this.element("p", message, this.querySelector("main")).setAttribute("role", "status");
  }

  quickSwitch(parent) {
    const form = this.element("div", "", parent);
    this.element("h3", "Create a test switch", form);
    const source = this.element("select", "", form);
    source.setAttribute("aria-label", "Switch source");
    this.element("option", "Select a light, switch or Toggle helper", source).value = "";
    for (const device of this.data.test_sources || []) {
      this.element("option", device.name + " · " + device.entity_id, source).value = device.entity_id;
    }
    const name = this.element("input", "", form);
    name.placeholder = "New switch name";
    name.setAttribute("aria-label", "New switch name");
    source.addEventListener("change", () => {
      const device = (this.data.test_sources || []).find((item) => item.entity_id === source.value);
      if (device) name.value = device.name + " Bridge";
    });
    this.button("Create test switch", async () => {
      if (!source.value || !name.value.trim()) throw new Error("Select a source and enter a name.");
      await this.connection.callWS({type: domain + "/create_test_switch", source: source.value, name: name.value.trim()});
      await this.refresh();
      const message = "Test switch created with ON and OFF actions. Select it in the wizard. Refresh devices if it is still registering.";
      this.element("p", message, this.querySelector("main")).setAttribute("role", "status");
    }, form);
  }

  render() {
    const {draft, devices} = this.data;
    const {provider, completed, next_step: step, steps, route} = draft;
    const selected = devices.find((device) => device.key === draft.key);
    const settings = "/config/integrations/integration/" + domain;
    this.replaceChildren();
    this.element("style", `
      ha-google-home-bridge main { color: var(--primary-text-color); }
      ha-google-home-bridge button {
        border: 1px solid var(--divider-color, #555); border-radius: 8px; padding: 7px 12px;
        cursor: pointer; color: var(--primary-text-color); background: var(--card-background-color);
      }
      ha-google-home-bridge button:disabled { opacity: .5; cursor: default; }
      ha-google-home-bridge .ghb-primary { background: var(--primary-color); color: var(--text-primary-color, #fff); }
      ha-google-home-bridge .ghb-card {
        display: grid; gap: 10px; padding: 16px; border: 1px solid var(--divider-color, #555);
        border-radius: 12px; background: var(--card-background-color);
      }
      ha-google-home-bridge .ghb-card input { display: block; margin: 4px 0; max-width: 100%; }
      ha-google-home-bridge .ghb-card code { display: block; overflow-wrap: anywhere; margin: 4px 0; }
      ha-google-home-bridge summary { cursor: pointer; padding: 8px 0; }
    `, this);
    const main = this.element("main", "", this);
    main.style.cssText = "max-width:750px;margin:auto;padding:24px;display:grid;gap:12px";
    this.element("h1", "Google Home Bridge", main);
    if (!route) {
      this.element("h2", "Choose a Google Home connection", main);
      for (const method of ["manual", "link"]) {
        this.button(method === "link" ? "Home Assistant Link" : "Manual Google Home", () => this.save("start", {provider: method}), main);
      }
    } else if (step) {
      this.element("h2", (completed.length + 1) + " of " + steps.length + " · " + stepTitles[step], main);
      const instructions = {
        device: "Choose an enabled test switch, or create one from an existing light, switch or Toggle helper below.",
        test: "Observe both state transitions. If the switch is OFF, start with Test ON. These tests run the saved actions.",
        exposure: provider === "link"
          ? "Sign in to Home Assistant Link and enable Google Home in Settings → Voice assistants. Expose the selected proxy below or from the Expose tab. If Link uses a YAML filter, update that filter instead."
          : "Follow the setup below to expose this switch using Home Assistant's native Google Home connection.",
        connection: provider === "link"
          ? "The test proxy is exposed. In Google Home, use Works with Google Home to link Home Assistant Cloud by Nabu Casa."
          : "In the Google Home app, tap Add → Link app or service → Works with Google. Choose your [test] integration, then sign in to Home Assistant.",
        discovery: "Confirm that the selected bridge proxy appears in Google Home. Distinguish it from the original source entity.",
        control: "Toggle the proxy in Google Home and verify the actual source changes in Home Assistant.",
        feedback: "Change the source directly in Home Assistant and confirm the new state appears in Google Home."
      };
      this.element("p", instructions[step], main);
      if (selected) this.element("p", selected.name + " · " + selected.entity_id, main);
      if (step === "device") {
        const choices = this.element("select", "", main);
        choices.setAttribute("aria-label", "Test switch");
        this.element("option", "Select an enabled test switch", choices).value = "";
        for (const device of devices) {
          if (device.enabled && device.entity_id && ["switch", "outlet"].includes(device.profile)) {
            this.element("option", device.name + " · " + device.entity_id, choices).value = device.key;
          }
        }
        choices.value = draft.key || "";
        choices.addEventListener("change", async () => {
          try {
            await this.save("select", {key: choices.value});
          } catch (error) {
            this.element("p", error.message || String(error), main).setAttribute("role", "alert");
          }
        });
      }
      if (step === "test" && selected) {
        for (const [command, label] of [["turn_on", "Test ON"], ["turn_off", "Test OFF"]]) {
          this.button(label, () => this.test(selected, command), main);
          if (draft.tested.includes(command)) this.element("span", label + " transition verified", main);
        }
      }
      if (step === "exposure" && provider === "link" && selected && this.linkExposureEditable && !draft.selected_exposed) {
        this.button("Expose through Link", async () => {
          if (!window.confirm("Expose " + selected.entity_id + " in Home Assistant Link?")) return;
          await this.connection.callWS({
            type: "homeassistant/expose_entity", assistants: ["cloud.google_assistant"],
            entity_ids: [selected.entity_id], should_expose: true
          });
          await this.refresh();
        }, main);
      }
      this.link("Open official setup instructions", provider === "link" ? linkGuide : manualGuide, main);
      if (step === "exposure" && provider === "manual" && selected) this.manualSetup(main, selected);
      if (step === "discovery" && provider === "manual" && this.data.manual_sync_available) {
        this.button("Request native sync", async () => {
          await this.connection.callWS({type: domain + "/request_sync"});
          this.element("p", "Sync requested. Confirm discovery in Google Home.", main).setAttribute("role", "status");
        }, main);
      }
      if (draft.blocker) this.element("p", draft.blocker, main).setAttribute("role", "status");
      let check;
      if (confirmations[step]) {
        const label = this.element("label", confirmations[step], main);
        check = this.element("input", "", label);
        check.type = "checkbox";
        label.prepend(check);
      }
      const advance = this.button("Continue", () => this.save("advance", {step, confirmed: Boolean(check?.checked)}), main);
      advance.className = "ghb-primary";
      advance.disabled = Boolean(draft.blocker || check);
      if (check) check.addEventListener("change", () => {
        advance.disabled = Boolean(draft.blocker || !check.checked);
      });
      this.button("Back", () => this.save("back"), main);
    } else {
      this.element("p", "Local checks verified and Google Home results confirmed for " + selected.name + ".", main);
      this.button("Review final check", () => this.save("back"), main);
    }
    const management = step && step !== "device" ? this.element("details", "", main) : main;
    this.element(management === main ? "h2" : "summary", "Virtual devices", management);
    this.quickSwitch(management);
    this.link("Advanced device options", settings, management);
    this.button("Refresh devices", () => this.refresh(), management);
    const search = this.element("input", "", management);
    search.placeholder = "Filter by device name, profile, or entity ID";
    search.setAttribute("aria-label", search.placeholder);
    const list = this.element("ul", "", management);
    const selection = new Map();
    const bulkActions = this.element("div", "", management);
    const areaSelector = this.element("select", "", bulkActions);
    areaSelector.setAttribute("aria-label", "Area for selected devices");
    this.element("option", "Select an area", areaSelector).value = "";
    for (const area of this.data.areas || []) {
      this.element("option", area.name, areaSelector).value = area.id;
    }
    const applyBulk = async (operation) => {
      const selected = [...selection.values()];
      if (!selected.length) throw new Error("Select at least one bridge device.");
      const labels = selected.map((device) => device.name).join(", ");
      if (!window.confirm(operation + " the following devices? " + labels)) return;
      if (operation === "expose" || operation === "unexpose") {
        if (!this.linkExposureEditable || selected.some((device) => !device.entity_id)) {
          throw new Error("Link exposure requires Google Home enabled in Link, no YAML filter, and registered entities.");
        }
        await this.connection.callWS({
          type: "homeassistant/expose_entity",
          assistants: ["cloud.google_assistant"],
          entity_ids: selected.map((device) => device.entity_id),
          should_expose: operation === "expose"
        });
        await this.refresh();
        return;
      }
      if (operation === "delete" && !window.confirm("Confirm these devices have been unexposed in their provider. Delete them?")) return;
      const command = {type: domain + "/bulk", operation, devices: selected.map((device) => device.key)};
      if (operation === "area") {
        if (!areaSelector.value) throw new Error("Select an area.");
        command.area_id = areaSelector.value;
      }
      const result = await this.connection.callWS(command);
      await this.refresh();
      const output = selected.map((device) => device.name + ": " + result[device.key]).join(" · ");
      this.element("p", output, this.querySelector("main")).setAttribute("role", "status");
    };
    for (const operation of ["enable", "disable", "duplicate", "area", "delete"]) {
      this.button(operation === "area" ? "Assign area to selected" : operation + " selected", () => applyBulk(operation), bulkActions);
    }
    if (provider === "link" && this.linkExposureEditable) {
      for (const operation of ["expose", "unexpose"]) {
        this.button(operation + " selected in Link", () => applyBulk(operation), bulkActions);
      }
    } else if (provider === "manual") {
      this.button("Preview selected manual exposure YAML", async () => {
        const selected = [...selection.values()];
        if (!selected.length || selected.some((device) => !device.entity_id)) {
          throw new Error("Select registered bridge devices.");
        }
        const preview = this.element("pre", selected.map((device) => device.entity_id + ":\n  expose: true").join("\n"), bulkActions);
        preview.setAttribute("role", "status");
      }, bulkActions);
    }
    for (const device of devices) {
      const id = device.entity_id || "pending";
      const row = this.element("li", device.name + " · " + device.profile + " · " + id +
        (device.enabled ? " · commands enabled" : " · commands disabled"), list);
      row.dataset.search = row.textContent.toLowerCase();
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.setAttribute("aria-label", "Select " + device.name);
      checkbox.addEventListener("change", () => {
        if (checkbox.checked) selection.set(device.key, device);
        else selection.delete(device.key);
      });
      row.prepend(checkbox);
      if (device.entity_id) {
        const entry = this.connection.states[device.entity_id];
        this.element("span", " · " + (entry?.state || "unavailable"), row);
        if (step !== "test" && device.enabled && ["switch", "outlet"].includes(device.profile)) {
          for (const command of ["turn_on", "turn_off"]) {
            this.button(command === "turn_on" ? "Test ON" : "Test OFF", () => this.test(device, command), row);
          }
        }
        if (provider === "link" && this.linkExposureEditable) {
          const exposed = this.exposed[device.entity_id]?.["cloud.google_assistant"] === true;
          this.button(exposed ? "Unexpose from Link" : "Expose through Link", async () => {
            if (!window.confirm((exposed ? "Unexpose " : "Expose ") + device.entity_id + " in Home Assistant Link?")) return;
            await this.connection.callWS({
              type: "homeassistant/expose_entity",
              assistants: ["cloud.google_assistant"],
              entity_ids: [device.entity_id],
              should_expose: !exposed
            });
            await this.refresh();
          }, row);
        } else if (provider === "manual") {
          const details = this.element("details", "", row);
          this.element("summary", "Manual exposure YAML", details);
          this.element("pre", device.entity_id + ":\n  expose: true", details);
          this.element("p", "Merge this under google_assistant.entity_config. Use expose: false to remove it. Validate the existing configuration before reloading.", details);
        }
      }
    }
    search.addEventListener("input", () => {
      for (const row of list.children) row.hidden = !row.dataset.search.includes(search.value.toLowerCase());
    });
  }
}
customElements.define("ha-google-home-bridge", BridgePanel);
