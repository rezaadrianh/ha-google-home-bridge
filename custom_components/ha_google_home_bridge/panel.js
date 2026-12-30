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

  manualSetup(parent) {
    const details = this.element("details", "", parent);
    this.element("summary", "Google Developer Console values", details);
    this.link("Open Google Home Developer Console", "https://console.home.google.com/", details);
    const project = this.element("input", "", details);
    project.placeholder = "Google project ID";
    project.setAttribute("aria-label", project.placeholder);
    const origin = this.element("input", "", details);
    origin.placeholder = "https://your-public-ha.example";
    origin.setAttribute("aria-label", "Public Home Assistant HTTPS origin");
    this.button("Show values", () => {
      let url;
      try {
        url = new URL(origin.value.trim());
      } catch {
        throw new Error("Enter a valid public HTTPS origin.");
      }
      if (url.protocol !== "https:" || url.username || url.password || url.pathname !== "/" ||
          url.search || url.hash || !/^[a-z][a-z0-9-]{4,29}$/.test(project.value.trim())) {
        throw new Error("Use an HTTPS origin and the Google project ID, without a path or credentials.");
      }
      const values = [
        ["OAuth client ID", "https://oauth-redirect.googleusercontent.com/r/" + project.value.trim()],
        ["Authorization URL", url.origin + "/auth/authorize"],
        ["Token URL", url.origin + "/auth/token"],
        ["Fulfillment URL", url.origin + "/api/google_assistant"]
      ];
      const prior = details.querySelector("[data-generated]");
      if (prior) prior.remove();
      const output = this.element("div", "", details);
      output.dataset.generated = "true";
      for (const [label, value] of values) {
        this.element("p", label, output);
        this.element("code", value, output);
        if (navigator.clipboard) this.button("Copy " + label, () => navigator.clipboard.writeText(value), output);
      }
      this.element("p", "Use the Home Assistant instructions for the Console-only client-secret field, scopes, and service-account key. Check external HTTPS from a separate network. This form validates format only.", output);
    }, details);
    this.link("Enable HomeGraph API in the same project", "https://console.cloud.google.com/apis/library/homegraph.googleapis.com", details);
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
          : "Complete the public HTTPS, Developer Console, and HomeGraph setup. Add the exact proxy entity ID to google_assistant.entity_config with expose: true. Check configuration, then reload or restart before linking in Google Home.",
        connection: provider === "link"
          ? "The test proxy is exposed. In Google Home, use Works with Google Home to link Home Assistant Cloud by Nabu Casa."
          : "Link the configured test service in Google Home and sign in to Home Assistant. Google performs the first device sync during linking.",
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
      this.link("Open official setup instructions", provider === "link" ? linkGuide : manualGuide, main);
      if (step === "exposure" && provider === "manual") this.manualSetup(main);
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
      advance.disabled = Boolean(draft.blocker || check);
      if (check) check.addEventListener("change", () => {
        advance.disabled = Boolean(draft.blocker || !check.checked);
      });
      this.button("Back", () => this.save("back"), main);
    } else {
      this.element("p", "Local checks verified and Google Home results confirmed for " + selected.name + ".", main);
      this.button("Review final check", () => this.save("back"), main);
    }
    this.element("h2", "Virtual devices", main);
    this.quickSwitch(main);
    this.link("Advanced device options", settings, main);
    this.button("Refresh devices", () => this.refresh(), main);
    const search = this.element("input", "", main);
    search.placeholder = "Filter by device name, profile, or entity ID";
    search.setAttribute("aria-label", search.placeholder);
    const list = this.element("ul", "", main);
    const selection = new Map();
    const bulkActions = this.element("div", "", main);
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
