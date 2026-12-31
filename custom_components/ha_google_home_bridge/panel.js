const domain = "ha_google_home_bridge";
const settings = "/config/integrations/integration/" + domain;
const manualGuide = "https://www.home-assistant.io/integrations/google_assistant/";
const linkGuide = "https://support.nabucasa.com/hc/en-us/articles/25619376817053-Google-Assistant";
const googleConsole = "https://console.home.google.com/";
const resultLabels = {
  completed: "Bridge finished the action call",
  unavailable: "Bridge commands are disabled or the device is unavailable",
  busy: "Bridge was already running an action",
  needs_review: "Bridge blocked an action that needs review",
  timed_out: "Bridge stopped waiting for the action",
  failed: "The action failed in Home Assistant"
};

const stepTitles = {
  device: "Choose a device",
  test: "Optional test in Home Assistant",
  exposure: "Connect the device to Google Home",
  connection: "Link your account in Google Home",
  discovery: "Find the device in Google Home",
  control: "Test control from Google Home",
  feedback: "Check that status updates in Google Home"
};
const confirmations = {
  connection: "I linked my Home Assistant account.",
  discovery: "I can see this device in Google Home.",
  control: "The Google Home control worked on my device.",
  feedback: "Google Home showed the new state after it changed in Home Assistant."
};

class BridgePanel extends HTMLElement {
  set hass(connection) {
    this.connection = connection;
    if (!this.loaded) {
      this.loaded = true;
      this.refresh();
    }
  }

  element(tag, label, parent, className) {
    const element = document.createElement(tag);
    element.textContent = label;
    if (className) element.className = className;
    parent.append(element);
    return element;
  }

  link(label, href, parent, external = false) {
    const link = this.element("a", label, parent);
    link.href = href;
    if (external) {
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    }
    return link;
  }

  button(label, action, parent, primary = false) {
    const button = this.element("button", label, parent, primary ? "ghb-primary" : "");
    button.type = "button";
    button.addEventListener("click", async () => {
      if (button.disabled) return;
      button.disabled = true;
      try {
        await action();
      } catch (error) {
        this.notice(error.message || String(error), true);
      } finally {
        button.disabled = false;
      }
    });
    return button;
  }

  notice(message, error = false) {
    this.message = message;
    this.messageError = error;
    if (this.noticeElement) {
      this.noticeElement.textContent = message;
      this.noticeElement.setAttribute("role", error ? "alert" : "status");
    }
  }

  async refresh() {
    try {
      this.data = await this.connection.callWS({type: domain + "/status"});
      this.restartNeeded = Boolean(this.data.restart_needed);
      this.render();
      const url = window.location && new URL(window.location.href);
      const key = url?.searchParams.get("device");
      if (key && this.openedKey !== key) {
        this.openedKey = key;
        const device = this.data.devices.find((item) => item.key === key);
        if (device?.test) await this.connectDevice(device);
        else if (device) this.notice("This device is saved. Enable commands or check availability before connecting it.");
      }
    } catch (error) {
      if (this.noticeElement) this.notice(error.message || String(error), true);
      else this.textContent = error.message || String(error);
    }
  }

  async save(action, fields = {}) {
    this.notice("");
    await this.connection.callWS({type: domain + "/save_onboarding", action, ...fields});
    await this.refresh();
  }

  async connectDevice(device) {
    const {draft, link_linked: link, manual_linked: manual} = this.data;
    if (draft.route) await this.save("connect", {key: device.key});
    else if (Boolean(link) !== Boolean(manual)) {
      await this.save("start", {provider: link ? "link" : "manual", key: device.key});
    } else {
      this.pendingKey = device.key;
      this.render();
      this.notice("Choose a Google Home connection for " + device.name + ".");
    }
    this.querySelector?.(".ghb-wizard")?.scrollIntoView({block: "start"});
  }

  deviceEvidence(parent, device) {
    const checks = device.verification || {};
    this.element("p", "Saved in Home Assistant", parent);
    if (device.exposed) this.element("p", "Exposed through this connection", parent);
    if (checks.sync_at) this.element("p", "Sync requested · " + new Date(checks.sync_at).toLocaleString(), parent);
    if (checks.discovered) this.element("p", "Found in Google Home · confirmed", parent);
    if (checks.control) this.element("p", "Control confirmed in Google Home", parent);
    if (checks.feedback) this.element("p", "State updates confirmed in Google Home", parent);
  }

  commandEvidence(parent, device) {
    const checks = device.verification || {};
    const message = checks.received_at
      ? "Latest Google command received by Home Assistant · " + new Date(checks.received_at).toLocaleString()
      : "No Google command has been observed for this device in this session.";
    this.element("p", message, parent, "ghb-muted");
    const result = checks.bridge_result;
    if (result && resultLabels[result.result]) {
      this.element("p", resultLabels[result.result] + " · " + new Date(result.at).toLocaleString(), parent, "ghb-muted");
    }
  }

  async manualRequest(values) {
    const response = await this.connection.fetchWithAuth("/api/" + domain + "/manual_exposure", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({confirm: true, ...values})
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.message || "Could not apply the configuration.");
    this.restartNeeded = result.restart_needed;
    await this.refresh();
    return result;
  }

  copy(label, value, parent) {
    const row = this.element("div", "", parent, "ghb-copy");
    this.element("strong", label, row);
    const output = this.element("input", "", row);
    output.value = value;
    output.readOnly = true;
    output.setAttribute("aria-label", label);
    this.button("Copy", async () => {
      if (navigator.clipboard) {
        try {
          await navigator.clipboard.writeText(value);
          this.notice(label + " copied.");
          return;
        } catch {
          // Selecting the text also works in nonsecure browser contexts.
        }
      }
      output.select();
      this.notice("Select Copy from your browser or keyboard.");
    }, row);
  }

  labeledInput(parent, label, placeholder, value) {
    const field = this.element("label", label, parent, "ghb-field");
    const input = this.element("input", "", field);
    input.placeholder = placeholder;
    input.value = value || "";
    return input;
  }

  restartCard(parent) {
    const card = this.element("section", "", parent, "ghb-card");
    this.element("h3", "Restart Home Assistant", card);
    this.element("p", "Configuration saved. After restarting, reopen this page and check the connection.", card);
    this.button("Restart Home Assistant", async () => {
      if (window.confirm("Restart Home Assistant now?")) await this.connection.callService("homeassistant", "restart");
    }, card, true);
    this.button("Check again", () => this.refresh(), card);
  }

  manualSetup(parent, selected) {
    if (this.data.draft.selected_exposed) {
      this.element("p", "Exposure ready in Home Assistant.", parent, "ghb-success");
      return;
    }
    if (this.restartNeeded) {
      this.restartCard(parent);
      return;
    }
    if (this.data.manual_available) {
      this.element("p", "Preview: add " + selected.entity_id + " to the existing Google Home configuration.", parent);
      this.button("Expose this device", async () => {
        if (window.confirm("Apply this exposure and create a Home Assistant YAML backup?")) {
          await this.manualRequest({target: selected.entity_id});
        }
      }, parent, true);
      return;
    }

    const draft = this.data.draft.manual_setup || {};
    const stage = draft.stage ?? 0;
    const save = async (stage, values = {}) => {
      await this.connection.callWS({type: domain + "/save_manual_progress", stage, ...values});
      await this.refresh();
    };
    const card = this.element("section", "", parent, "ghb-card ghb-manual");
    const heading = (title, description) => {
      this.element("div", "Google project setup · " + (stage + 1) + " of 9", card, "ghb-muted");
      this.element("h3", title, card);
      this.element("p", description, card);
    };
    const next = (label = "Next") => this.button(label, () => save(stage + 1), card, true);
    const projectUrl = googleConsole + "projects/" + encodeURIComponent(draft.project || "");
    const projectQuery = "?project=" + encodeURIComponent(draft.project || "");

    switch (stage) {
      case 0: {
        heading("Check your public Home Assistant address", "Google needs an HTTPS address it can reach from outside your home.");
        const origin = this.labeledInput(card, "Public HTTPS address", "https://your-ha.example", draft.origin);
        this.element("p", "Open the address on your phone with Wi-Fi off. Check that the Home Assistant login page loads.", card);
        this.link("Home Assistant remote access options", "https://www.home-assistant.io/docs/configuration/remote/", card, true);
        this.button("HTTPS works · Next", async () => {
          let url;
          try { url = new URL(origin.value.trim()); } catch { throw new Error("Enter your full HTTPS address."); }
          if (url.protocol !== "https:" || url.username || url.password || url.pathname !== "/" || url.search || url.hash) {
            throw new Error("Enter the HTTPS address without a path, query, or credentials.");
          }
          await save(1, {origin: url.origin});
        }, card, true);
        break;
      }
      case 1: {
        heading("Create or open a Google project", "The project groups your Google Home configuration and credentials.");
        this.link("Open Google Home Developer Console", googleConsole + "projects", card, true);
        this.element("p", "Choose Create a project → Create project, enter a name, and select Create project. To reuse an existing project, select Open.", card);
        const project = this.labeledInput(card, "Project ID shown under the project name", "your-google-project-id", draft.project);
        this.button("Next", async () => {
          if (!/^[a-z][a-z0-9-]{4,28}[a-z0-9]$/.test(project.value.trim())) {
            throw new Error("Enter the Project ID below the project name.");
          }
          await save(2, {project: project.value.trim()});
        }, card, true);
        break;
      }
      case 2:
        heading("Add Cloud-to-cloud integration", "This creates the service you will select in Google Home.");
        this.link("Open your Google project", projectUrl, card, true);
        this.element("p", "Choose Add Cloud-to-cloud integration → Next: Develop → Next: Setup. Enter an integration name and choose the device types you plan to expose.", card);
        if (selected.capabilities?.type) this.element("p", "For this device, start with " + selected.capabilities.type.replaceAll("_", " ").toLowerCase() + ".", card);
        this.element("p", "In App branding, upload a square 144 × 144 PNG.", card);
        this.link("Google icon and branding requirements", "https://developers.home.google.com/cloud-to-cloud/integration/create", card, true);
        next();
        break;
      case 3:
        heading("Fill in Account Linking and fulfillment", "These fields let Google sign in to Home Assistant and send device commands.");
        this.copy("OAuth client ID", "https://oauth-redirect.googleusercontent.com/r/" + draft.project, card);
        this.copy("Authorization URL", draft.origin + "/auth/authorize", card);
        this.copy("Token URL", draft.origin + "/auth/token", card);
        this.copy("Cloud fulfillment URL", draft.origin + "/api/google_assistant", card);
        this.element("p", "Enter a Client Secret with letters and numbers in Google. Add email and name as separate scopes. Leave HTTP Basic auth unchecked. Skip App Flip and Local fulfillment for this setup.", card);
        next();
        break;
      case 4:
        heading("Save your draft in Google", "Save the settings to make your test integration available for account linking.");
        this.link("Open your Google project", projectUrl, card, true);
        this.element("p", "Click Save. Check that you see Draft. You can use the draft with your Google account.", card);
        next("Draft saved · Next");
        break;
      case 5:
        heading("Create a service account", "Home Assistant uses this account for device sync and status updates.");
        this.link("Open Service Accounts in this project", "https://console.cloud.google.com/iam-admin/serviceaccounts" + projectQuery, card, true);
        this.element("p", "Choose Create service account. Enter a name → Create and Continue → Service Account Token Creator → Continue → Done.", card);
        this.element("p", "You can also start from your project’s Analytics → APIs & Services → Credentials → Create credentials → Service account.", card);
        next();
        break;
      case 6:
        heading("Download the JSON key", "You will select this downloaded file in the wizard.");
        this.link("Open Service Accounts", "https://console.cloud.google.com/iam-admin/serviceaccounts" + projectQuery, card, true);
        this.element("p", "Open the account you created. Choose Keys → Add key → Create new key → JSON → Create.", card);
        next("JSON downloaded · Next");
        break;
      case 7:
        heading("Enable the HomeGraph API", "Home Assistant uses it to sync devices and send state updates to Google.");
        this.link("Open HomeGraph API in this project", "https://console.cloud.google.com/apis/library/homegraph.googleapis.com" + projectQuery, card, true);
        this.element("p", "Check the Project ID and click Enable. If the page shows Manage, the API is already enabled.", card);
        next("HomeGraph enabled · Next");
        break;
      case 8: {
        heading("Apply the settings in Home Assistant", "The wizard validates the config, stores the key privately, and creates a backup.");
        this.element("p", "Project: " + draft.project + " · Exposure: " + selected.entity_id + " · Report State: enabled", card);
        const label = this.element("label", "Downloaded Google service account JSON", card, "ghb-field");
        const file = this.element("input", "", label);
        file.type = "file";
        file.accept = ".json,application/json";
        this.button("Apply configuration", async () => {
          if (!window.isSecureContext) throw new Error("Open Home Assistant over HTTPS before choosing the key.");
          const selectedFile = file.files?.[0];
          if (!selectedFile || selectedFile.size > 12000) throw new Error("Choose the service account JSON downloaded from Google.");
          let key;
          try { key = JSON.parse(await selectedFile.text()); } catch { throw new Error("This is not a valid JSON file."); }
          if (!window.confirm("Apply the settings shown above and create a backup?")) return;
          await this.manualRequest({project: draft.project, key, target: selected.entity_id});
        }, card, true);
        break;
      }
      default:
        throw new Error("Unknown Google setup step.");
    }
    if (stage > 0) this.button("Back one setup step", () => save(stage - 1), card);
  }

  async test(device, command) {
    const result = await this.connection.callWS({type: domain + "/test_device", key: device.key, command});
    await this.refresh();
    this.notice(result.verified ? "Test verified." : "No matching change. Current state: " + result.state);
  }

  async changeExposure(devices, expose) {
    if (!devices.length || devices.some((device) => !device.entity_id)) {
      throw new Error("Select registered devices.");
    }
    const labels = devices.map((device) => device.name).join(", ");
    if (!window.confirm((expose ? "Expose in Google Home: " : "Stop exposing in Google Home: ") + labels + "?")) return;
    if (this.data.draft.provider === "link") {
      await this.connection.callWS({
        type: "homeassistant/expose_entity", assistants: ["cloud.google_assistant"],
        entity_ids: devices.map((device) => device.entity_id), should_expose: expose
      });
      await this.refresh();
    } else {
      await this.manualRequest({devices: devices.map((device) => device.key), expose});
    }
    this.notice(this.restartNeeded ? "Changes saved. Restart Home Assistant to apply them." : "Google Home exposure updated.");
  }

  wizard(parent, draft, devices) {
    const {provider, completed, next_step: step, steps, route, test} = draft;
    const selected = devices.find((device) => device.key === draft.key);
    const card = this.element("section", "", parent, "ghb-card ghb-wizard");
    if (!route) {
      this.element("h2", "Connect Google Home", card);
      const choices = this.data.link_linked ? ["link", "manual"] : ["manual", "link"];
      for (const method of choices) {
        const linked = method === "link" ? this.data.link_linked : this.data.manual_linked;
        const label = method === "link" ? "Home Assistant Link" : "Google Developer project";
        this.button(label + (linked ? " · already connected" : ""), () => this.save("start", {
          provider: method, ...(this.pendingKey ? {key: this.pendingKey} : {})
        }), card, linked);
      }
      return;
    }
    if (!step) {
      this.element("h2", "Setup complete", card);
      this.element("p", selected?.name + " is ready to use in Google Home.", card, "ghb-success");
      this.button("Review final check", () => this.save("back"), card);
      return;
    }

    this.element("div", "Step " + (completed.length + 1) + " of " + steps.length, card, "ghb-muted");
    this.element("h2", stepTitles[step], card);
    if (selected) this.element("p", selected.name, card, "ghb-muted");
    let confirmation = confirmations[step];
    switch (step) {
      case "device": {
        const label = this.element("label", "Device to set up", card, "ghb-field");
        const choices = this.element("select", "", label);
        this.element("option", "Choose a device", choices).value = "";
        for (const device of devices.filter((item) => item.test)) {
          this.element("option", device.name, choices).value = device.key;
        }
        choices.value = draft.key || "";
        choices.addEventListener("change", async () => {
          if (!choices.value) return;
          try { await this.save("select", {key: choices.value}); } catch (error) { this.notice(error.message, true); }
        });
        if (!devices.some((device) => device.test)) {
          this.element("p", "Use Add service on the integration page to add your first device.", card);
          this.link("Open Integrations", settings, card);
        }
        break;
      }
      case "test":
        if (test === "power" && selected) {
          this.element("p", "The test buttons change the device's power. Select Next to continue without testing.", card);
          const actions = this.element("div", "", card, "ghb-actions");
          for (const [command, label] of [["turn_on", "Test ON"], ["turn_off", "Test OFF"]]) {
            this.button(label + (draft.tested.includes(command) ? " ✓" : ""), () => this.test(selected, command), actions);
          }
        } else if (test) {
          const instructions = test === "state"
            ? "Open the entity in Home Assistant and check its current value and unit, if shown."
            : "Open the device in Home Assistant and try its control. For a scene or automation, verify the expected result.";
          this.element("p", instructions, card);
          if (selected?.entity_id) this.button("Open entity", () => this.moreInfo(selected.entity_id), card);
          confirmation = "I verified the result in Home Assistant (optional).";
          this.element("p", "You can select Next without testing.", card);
        }
        break;
      case "exposure":
        if (selected && provider === "manual") this.manualSetup(card, selected);
        if (selected && provider === "link" && !draft.selected_exposed) {
          if (draft.link_editable) {
            this.button("Expose through Link", () => this.changeExposure([selected], true), card, true);
          } else {
            this.element("p", "Enable Google Home in Home Assistant Link. If you use a YAML exposure filter, update the filter before continuing.", card);
            this.link("Open Voice assistants", "/config/voice-assistants", card);
            this.link("Home Assistant Link setup", linkGuide, card, true);
          }
        }
        break;
      case "connection":
        this.element("p", "On your phone, open Google Home → Devices → + Add → Works with Google Home.", card);
        this.element("p", provider === "link" ? "Choose Home Assistant Cloud by Nabu Casa and sign in." :
          "Choose [test] followed by your integration name, then sign in to Home Assistant. Use the Google account that owns or can test the project.", card);
        break;
      case "discovery":
        this.element("p", "Open Devices in the Google Home app and find this device by name.", card);
        if (provider === "manual" && this.data.manual_sync_available) {
          this.button("Request device sync", async () => {
            await this.connection.callWS({type: domain + "/request_sync", key: draft.key});
            await this.refresh();
            this.notice("Sync requested. Check your Google Home devices again.");
          }, card);
        } else if (provider === "link") {
          this.element("p", "If the device is missing, ask Google to sync your devices and check again.", card, "ghb-muted");
        }
        if (selected) this.deviceEvidence(card, selected);
        break;
      case "control":
        this.element("p", selected?.capabilities?.traits.includes("Brightness")
          ? "In Google Home, turn the lamp on and set it to 50%. Check the lamp and its brightness in Home Assistant."
          : "Try the device control in Google Home. Verify the result in Home Assistant.", card);
        if (selected) this.commandEvidence(card, selected);
        this.button("Refresh command status", () => this.refresh(), card);
        break;
      case "feedback":
        this.element("p", "Change or observe the source in Home Assistant. Check that the same state or value appears in Google Home.", card);
        break;
    }

    let check;
    if (confirmation) {
      const label = this.element("label", confirmation, card, "ghb-confirm");
      check = this.element("input", "", label);
      check.type = "checkbox";
      if (step === "test") check.checked = Boolean(draft.manual_test);
      label.prepend(check);
    }
    const confirmationRequired = Boolean(check) && step !== "test";
    const blocked = Boolean(draft.blocker);
    if (blocked && !["device", "exposure"].includes(step)) {
      this.element("p", draft.blocker, card, "ghb-muted");
    }
    const actions = this.element("div", "", card, "ghb-actions");
    this.button("Back", () => this.save("back"), actions);
    if (blocked && ["connection", "exposure", "device"].includes(step)) {
      this.button("Check again", () => this.refresh(), actions);
    }
    if (step !== "exposure" || !blocked) {
      const last = completed.length + 1 === steps.length;
      const advance = this.button(last ? "Finish" : "Next", () => this.save("advance", {step, confirmed: Boolean(check?.checked)}), actions, true);
      advance.disabled = blocked || confirmationRequired;
      if (confirmationRequired) check.addEventListener("change", () => { advance.disabled = blocked || !check.checked; });
    }
  }

  moreInfo(entityId) {
    this.dispatchEvent(new CustomEvent("hass-more-info", {
      bubbles: true, composed: true, detail: {entityId}
    }));
  }

  manage(parent, draft, devices) {
    const panel = this.element("section", "", parent, "ghb-card ghb-management");
    const header = this.element("header", "", panel, "ghb-row");
    this.element("h2", "Google Home devices", header);
    this.link("Add service in Integrations", settings, header);
    if (!devices.length) {
      this.element("p", "Add an entity or virtual device to get started.", panel, "ghb-muted");
      return;
    }
    const search = this.labeledInput(panel, "Search devices", "Name or entity ID");
    search.type = "search";
    const selected = new Map();
    const toolbar = this.element("div", "", panel, "ghb-actions");
    toolbar.hidden = true;
    const area = this.element("select", "", toolbar);
    area.setAttribute("aria-label", "Area for selected virtual devices");
    this.element("option", "Choose an area", area).value = "";
    for (const item of this.data.areas || []) this.element("option", item.name, area).value = item.id;

    const availableExposure = draft.provider === "link" ? draft.link_editable : this.data.manual_available;
    const bulk = async (operation) => {
      const devices = [...selected.values()];
      if (operation === "expose" || operation === "unexpose") return this.changeExposure(devices, operation === "expose");
      if (operation === "area" && !area.value) throw new Error("Choose an area for your virtual devices.");
      if (operation === "delete" && !window.confirm("Remove the selected Bridge records? Existing Google exposure is managed separately.")) return;
      const message = {type: domain + "/bulk", operation, devices: devices.map((device) => device.key)};
      if (operation === "area") message.area_id = area.value;
      const result = await this.connection.callWS(message);
      await this.refresh();
      this.notice(devices.map((device) => device.name + " · " + ({
        updated: "updated", native_entity: "managed by the original integration", missing: "removed",
        needs_review: "mapping needs review", not_registered: "not registered"
      }[result[device.key]] || "check configuration")).join(" | "));
    };
    for (const [action, label] of [
      ["area", "Set area"], ["enable", "Enable"], ["disable", "Disable"],
      ["duplicate", "Duplicate"], ["delete", "Remove records"]
    ]) this.button(label, () => bulk(action), toolbar);
    if (availableExposure) {
      this.button("Expose", () => bulk("expose"), toolbar);
      this.button("Stop exposure", () => bulk("unexpose"), toolbar);
    }
    const list = this.element("div", "", panel, "ghb-devices");
    for (const device of devices) {
      const row = this.element("article", "", list, "ghb-device");
      row.dataset.search = [device.name, device.profile, device.entity_id].join(" ").toLowerCase();
      const title = this.element("div", "", row, "ghb-row");
      const select = this.element("input", "", title);
      select.type = "checkbox";
      select.setAttribute("aria-label", "Select " + device.name);
      select.addEventListener("change", () => {
        if (select.checked) selected.set(device.key, device);
        else selected.delete(device.key);
        toolbar.hidden = selected.size === 0;
      });
      this.element("strong", device.name, title);
      const type = (device.capabilities?.type || device.profile).replaceAll("_", " ").toLowerCase();
      const checks = device.verification || {};
      const complete = checks.discovered && (device.test === "state" || checks.control) && (device.test === "trigger" || checks.feedback);
      const state = checks.control ? "Control confirmed" : checks.discovered ? "Found in Google Home" :
        device.exposed ? checks.sync_at ? "Sync requested" : "Exposed" : "Saved in Home Assistant";
      this.element("span", type + " · " + state, row, "ghb-muted");
      if (device.test && !complete) {
        this.button(device.exposed ? "Continue verification" : "Set up in Google Home", () => this.connectDevice(device), row, true);
      } else {
        this.link("Edit in Integrations", settings, row);
      }
      const details = this.element("details", "", row);
      this.element("summary", "Device options", details);
      this.deviceEvidence(details, device);
      this.commandEvidence(details, device);
      if (device.entity_id) {
        this.element("p", device.entity_id + (device.state ? " · " + device.state : ""), details);
        this.button("Open entity", () => this.moreInfo(device.entity_id), details);
      }
      if (device.capabilities?.traits.length) this.element("p", device.capabilities.traits.join(", "), details);
      if (device.test === "power") {
        this.button("Test ON", () => this.test(device, "turn_on"), details);
        this.button("Test OFF", () => this.test(device, "turn_off"), details);
      }
      const other = devices.find((item) => item.key !== device.key && item.exposed && item.source && item.source === device.source);
      if (other) this.element("p", "This source also appears in Google Home as " + other.name + ".", details, "ghb-muted");
      if (device.exposed && availableExposure) {
        this.button("Stop exposure", () => this.changeExposure([device], false), details);
      }
      if (device.test && !complete) this.link("Edit in Integrations", settings, details);
    }
    search.addEventListener("input", () => {
      for (const row of list.children) row.hidden = !row.dataset.search.includes(search.value.trim().toLowerCase());
    });
  }

  render() {
    const {draft, devices} = this.data;
    this.replaceChildren();
    this.element("style", `
      ha-google-home-bridge main { max-width: 860px; margin: auto; padding: 24px; display: grid; gap: 16px; }
      ha-google-home-bridge h1, ha-google-home-bridge h2, ha-google-home-bridge h3, ha-google-home-bridge p { margin: 0; }
      ha-google-home-bridge button, ha-google-home-bridge input:not([type=checkbox]), ha-google-home-bridge select {
        border: 1px solid var(--divider-color, #777); border-radius: 8px; padding: 8px 12px;
        color: var(--primary-text-color, inherit); background: var(--card-background-color, transparent);
        font: inherit; max-width: 100%; box-sizing: border-box;
      }
      ha-google-home-bridge button { cursor: pointer; min-height: 40px; }
      ha-google-home-bridge button:disabled { opacity: .5; cursor: default; }
      ha-google-home-bridge .ghb-primary { background: var(--primary-color, #087c9c); color: var(--text-primary-color, #fff); }
      ha-google-home-bridge .ghb-card, ha-google-home-bridge .ghb-device {
        display: grid; gap: 12px; padding: 16px; border: 1px solid var(--divider-color, #777);
        border-radius: 12px; background: var(--card-background-color, transparent);
      }
      ha-google-home-bridge .ghb-card button { justify-self: start; }
      ha-google-home-bridge .ghb-actions, ha-google-home-bridge .ghb-row, ha-google-home-bridge .ghb-confirm {
        display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
      }
      ha-google-home-bridge header.ghb-row { justify-content: space-between; }
      ha-google-home-bridge .ghb-devices { display: grid; gap: 8px; grid-template-columns: repeat(auto-fit, minmax(min(100%, 290px), 1fr)); }
      ha-google-home-bridge .ghb-muted { color: var(--secondary-text-color); }
      ha-google-home-bridge .ghb-success { color: var(--success-color, #39864b); }
      ha-google-home-bridge .ghb-copy { display: grid; align-items: center; grid-template-columns: 1fr auto; gap: 6px; }
      ha-google-home-bridge .ghb-copy strong { grid-column: 1 / -1; }
      ha-google-home-bridge .ghb-field { display: grid; gap: 4px; }
      ha-google-home-bridge details { overflow-wrap: anywhere; }
      ha-google-home-bridge details button, ha-google-home-bridge details a { margin: 6px 8px 6px 0; }
      ha-google-home-bridge summary { cursor: pointer; padding: 4px 0; }
      ha-google-home-bridge [hidden], ha-google-home-bridge .ghb-notice:empty { display: none !important; }
      @media (max-width: 560px) { ha-google-home-bridge main { padding: 12px; } }
    `, this);
    const main = this.element("main", "", this);
    this.link("Back to Integrations", settings, main);
    this.element("h1", "Google Home Bridge", main);
    this.noticeElement = this.element("p", this.message || "", main, "ghb-notice");
    this.noticeElement.setAttribute("role", this.messageError ? "alert" : "status");
    this.wizard(main, draft, devices);
    if (this.restartNeeded && draft.next_step !== "exposure") this.restartCard(main);
    this.manage(main, draft, devices);
  }
}
customElements.define("ha-google-home-bridge", BridgePanel);
