// Verify the wizard and device cards without a browser or a Google account.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");

class Element {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.dataset = {};
    this.listeners = {};
    this.textContent = "";
  }

  append(child) { this.children.push(child); }
  prepend(child) { this.children.unshift(child); }
  replaceChildren() { this.children = []; }
  setAttribute() {}
  addEventListener(event, listener) { this.listeners[event] = listener; }
}

let Panel;
vm.runInNewContext(
  readFileSync(path.join(__dirname, "../custom_components/ha_google_home_bridge/panel.js"), "utf8"),
  {
    HTMLElement: Element, document: {createElement: (tag) => new Element(tag)},
    URL, navigator: {}, window: {confirm: () => true, isSecureContext: true},
    customElements: {define: (_, implementation) => { Panel = implementation; }}
  }
);

const lamp = {
  key: "lamp", name: "Desklamp", entity_id: "light.desklamp_2", test: "power",
  enabled: true, profile: "light", mode: "native", exposed: false,
  capabilities: {type: "LIGHT", traits: ["OnOff", "Brightness", "ColorSetting"]}
};
const localSteps = ["device", "test", "exposure"];
const makePanel = (draft, fields = {}) => {
  const panel = new Panel();
  panel.data = {draft: {key: "lamp", provider: "manual", route: "manual", steps: localSteps, ...draft}, devices: [lamp], ...fields};
  panel.connection = {};
  panel.render();
  return panel;
};
const elements = (root) => [root, ...root.children.flatMap(elements)];
const find = (root, label) => elements(root).find((item) => item.textContent === label);
const click = (panel, label) => find(panel, label).listeners.click();

for (const kind of ["power", "state"]) {
  test(`local ${kind} test can be skipped without sending a device command`, async () => {
    const panel = makePanel({
      next_step: "test", completed: ["device"], test: kind, tested: [],
    });
    const commands = [];
    panel.connection.callWS = (payload) => { commands.push({...payload}); };
    panel.refresh = () => {};
    assert.equal(find(panel, "Next").disabled, false);
    if (kind === "power") {
      assert.ok(find(panel, "Test ON"));
      assert.ok(find(panel, "Test OFF"));
    }
    await click(panel, "Next");
    assert.deepEqual(commands, [{
      type: "ha_google_home_bridge/save_onboarding", action: "advance", step: "test", confirmed: false,
    }]);
  });
}

test("fresh Link offers a native exposure action before account registration", async () => {
  const panel = makePanel({
    provider: "link", route: "link_new", next_step: "exposure", completed: ["device", "test"],
    link_editable: true, linked: false, blocker: "Expose the device."
  });
  let message;
  panel.connection.callWS = (payload) => { message = JSON.parse(JSON.stringify(payload)); };
  panel.refresh = () => {};
  assert.ok(find(panel, "Expose through Link"));
  assert.ok(!find(panel, "Next"));
  await click(panel, "Expose through Link");
  assert.deepEqual(message, {
    type: "homeassistant/expose_entity", assistants: ["cloud.google_assistant"],
    entity_ids: ["light.desklamp_2"], should_expose: true
  });
});

test("Google confirmation requires an explicit checkbox", async () => {
  const panel = makePanel({
    next_step: "discovery", completed: localSteps, steps: [...localSteps, "discovery", "control", "feedback"]
  });
  const button = find(panel, "Next");
  assert.equal(button.disabled, true);
  const checkbox = find(panel, "I can see this device in Google Home.").children[0];
  checkbox.checked = true;
  checkbox.listeners.change();
  assert.equal(button.disabled, false);
  let submitted;
  panel.save = (action, fields) => { submitted = {...fields, action}; };
  await button.listeners.click();
  assert.deepEqual(submitted, {action: "advance", step: "discovery", confirmed: true});
});

test("Project ID, OAuth, IAM, HomeGraph, and upload have separate resumable steps", async () => {
  const panel = makePanel({
    next_step: "exposure", completed: ["device", "test"], blocker: "Expose this device."
  });
  panel.connection.callWS = ({stage, project, origin}) => {
    panel.data.draft.manual_setup = {
      ...panel.data.draft.manual_setup, stage, ...(project ? {project} : {}), ...(origin ? {origin} : {})
    };
  };
  panel.refresh = () => panel.render();
  elements(panel).find((item) => item.placeholder === "https://your-ha.example").value = "https://fixture.example";
  await click(panel, "HTTPS works · Next");
  elements(panel).find((item) => item.placeholder === "your-google-project-id").value = "fixture-project-012";
  await click(panel, "Next");
  assert.ok(find(panel, "Add Cloud-to-cloud integration"));
  await click(panel, "Next");
  assert.ok(elements(panel).some((item) => item.value === "https://fixture.example/api/google_assistant"));
  await click(panel, "Back one setup step");
  assert.ok(find(panel, "Add Cloud-to-cloud integration"));
  await click(panel, "Next");
  await click(panel, "Next");
  await click(panel, "Draft saved · Next");
  assert.ok(find(panel, "Create a service account"));
  await click(panel, "Next");
  await click(panel, "JSON downloaded · Next");
  assert.ok(elements(panel).some((item) => item.href === "https://console.cloud.google.com/apis/library/homegraph.googleapis.com?project=fixture-project-012"));
  await click(panel, "HomeGraph enabled · Next");
  assert.ok(elements(panel).some((item) => item.type === "file"));
});

test("existing manual setup does not require project details or a new key", async () => {
  const panel = makePanel({
    next_step: "exposure", completed: ["device", "test"], blocker: "Expose this device."
  }, {manual_available: true});
  let call;
  panel.connection.fetchWithAuth = (path, args) => {
    call = [path, JSON.parse(args.body)];
    return {ok: true, json: () => ({exposed: true, restart_needed: false})};
  };
  panel.refresh = () => {};
  assert.ok(!elements(panel).some((item) => item.type === "file"));
  await click(panel, "Expose this device");
  assert.deepEqual(call, ["/api/ha_google_home_bridge/manual_exposure", {confirm: true, target: "light.desklamp_2"}]);
});

test("bulk actions stay hidden until the device is selected", () => {
  const panel = makePanel({
    next_step: null, completed: localSteps
  });
  const toolbar = elements(panel).find((item) => item.className === "ghb-actions");
  assert.equal(toolbar.hidden, true);
  const select = elements(panel).find((item) => item.type === "checkbox");
  select.checked = true;
  select.listeners.change();
  assert.equal(toolbar.hidden, false);
});

test("a device card starts directly on the only linked Google provider", async () => {
  const panel = makePanel({route: null, completed: []}, {manual_linked: true});
  let request;
  panel.save = (action, values) => { request = {action, ...values}; };
  await click(panel, "Set up in Google Home");
  assert.deepEqual(request, {action: "start", provider: "manual", key: "lamp"});
});

test("sync request and observed command do not confirm control", async () => {
  const device = {...lamp, exposed: true, verification: {
    sync_at: "2026-12-30T01:00:00Z", received_at: "2026-12-30T01:00:01Z",
    discovered: false, control: false, feedback: false,
  }};
  const panel = makePanel({
    next_step: "discovery", completed: localSteps, steps: [...localSteps, "discovery", "control", "feedback"]
  }, {devices: [device], manual_sync_available: true});
  const calls = [];
  panel.connection.callWS = (payload) => { calls.push({...payload}); };
  panel.refresh = () => {};
  assert.ok(elements(panel).some((element) => element.textContent.startsWith("Sync requested")));
  assert.ok(find(panel, "Continue verification"));
  assert.ok(!find(panel, "Control confirmed in Google Home"));
  assert.equal(find(panel, "Next").disabled, true);
  await click(panel, "Request device sync");
  assert.deepEqual(calls, [{type: "ha_google_home_bridge/request_sync", key: "lamp"}]);
});
