// Run the panel against small DOM and Home Assistant stubs, without a browser or a cloud account.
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
    this.style = {};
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
const session = new Map();
vm.runInNewContext(
  readFileSync(path.join(__dirname, "../custom_components/ha_google_home_bridge/panel.js"), "utf8"),
  {
    HTMLElement: Element, document: {createElement: (tag) => new Element(tag)},
    URL, navigator: {}, window: {confirm: () => true, isSecureContext: true},
    sessionStorage: {
      getItem: (key) => session.get(key),
      setItem: (key, value) => session.set(key, value)
    },
    customElements: {define: (_, implementation) => { Panel = implementation; }}
  }
);

const render = (draft) => {
  const panel = new Panel();
  panel.data = {
    draft,
    devices: [{key: "switch", name: "Bridge Test", entity_id: "switch.bridge_test", enabled: true, profile: "switch"}]
  };
  panel.connection = {states: {"switch.bridge_test": {state: "off"}}};
  panel.exposed = {};
  panel.linkExposureEditable = draft.link_editable;
  panel.render();
  return panel;
};

function elements(root) {
  return [root, ...root.children.flatMap(elements)];
}

test("fresh Link offers exposure before account registration", () => {
  const panel = render({
    provider: "link", route: "link_new", key: "switch", next_step: "exposure",
    steps: ["device", "test", "exposure", "connection"], completed: ["device", "test"],
    link_editable: true, linked: false, tested: ["turn_on", "turn_off"], blocker: "Expose the selected proxy."
  });
  const view = elements(panel);
  assert.ok(view.some((item) => item.textContent === "Expose through Link"));
  assert.ok(view.some((item) => item.tag === "h2" && item.textContent.endsWith("Expose the selected proxy")));
  assert.equal(view.find((item) => item.textContent === "Continue").disabled, true);
});

test("each Google confirmation is an explicit user action", async () => {
  const panel = render({
    provider: "link", route: "link_existing", key: "switch", next_step: "discovery",
    steps: ["device", "test", "exposure", "discovery", "control", "feedback"],
    completed: ["device", "test", "exposure"], linked: true
  });
  const view = elements(panel);
  const button = view.find((item) => item.textContent === "Continue");
  assert.equal(button.disabled, true);
  const checkbox = view.find((item) => item.tag === "label").children[0];
  checkbox.checked = true;
  checkbox.listeners.change();
  assert.equal(button.disabled, false);
  let submitted;
  panel.save = (action, fields) => { submitted = {...fields, action}; };
  await button.listeners.click();
  assert.deepEqual(submitted, {action: "advance", step: "discovery", confirmed: true});
});

test("the sidebar creates a test switch and retains its inputs on a rejected request", async () => {
  const panel = new Panel();
  panel.data = {test_sources: [{entity_id: "light.desklamp", name: "Desklamp"}]};
  const root = new Element("section");
  panel.quickSwitch(root);
  const view = elements(root);
  const select = view.find((item) => item.tag === "select");
  const name = view.find((item) => item.tag === "input");
  const create = view.find((item) => item.tag === "button");
  select.value = "light.desklamp";
  select.listeners.change();
  let payload;
  panel.connection = {callWS: (message) => {
    payload = {...message};
    throw new Error("Test rejection");
  }};
  await create.listeners.click();
  assert.equal(select.value, "light.desklamp");
  assert.equal(name.value, "Desklamp Bridge");
  assert.deepEqual(payload, {
    type: "ha_google_home_bridge/create_test_switch",
    source: "light.desklamp", name: "Desklamp Bridge",
  });
  assert.ok(elements(root).some((item) => item.textContent === "Test rejection"));
});

test("manual Google Home guides fresh projects through Console and HomeGraph", async () => {
  session.clear();
  const panel = render({
    provider: "manual", route: "manual", key: "switch", next_step: "exposure",
    steps: ["device", "test", "exposure"], completed: ["device", "test"]
  });
  let view = elements(panel);
  view.find((item) => item.placeholder === "your-google-project-id").value = "fixture-project-012";
  view.find((item) => item.placeholder === "https://your-ha.example").value = "https://fixture.example";
  await view.find((item) => item.textContent === "Next: connect Google to HA").listeners.click();
  view = elements(panel);
  assert.ok(view.some((item) => item.textContent === "https://fixture.example/api/google_assistant"));
  assert.ok(view.some((item) => item.textContent.includes("email and name as separate scopes")));
  await view.find((item) => item.textContent === "Saved in Google").listeners.click();
  view = elements(panel);
  assert.ok(view.some((item) => item.href === "https://console.cloud.google.com/apis/library/homegraph.googleapis.com?project=fixture-project-012"));
  await view.find((item) => item.textContent === "I have the JSON key").listeners.click();
  assert.ok(elements(panel).some((item) => item.type === "file"));
});

test("existing manual setup applies exposure without project details or a new key", async () => {
  session.clear();
  const panel = render({
    provider: "manual", route: "manual", key: "switch", next_step: "exposure",
    steps: ["device", "test", "exposure"], completed: ["device", "test"]
  });
  panel.data.manual_available = true;
  let call;
  panel.connection.fetchWithAuth = (path, args) => {
    call = [path, JSON.parse(args.body)];
    return {ok: true, json: () => ({exposed: true, restart_needed: false})};
  };
  panel.refresh = () => {};
  panel.render();
  const view = elements(panel);
  assert.ok(!view.some((item) => item.type === "file"));
  await view.find((item) => item.textContent === "Expose this switch").listeners.click();
  assert.deepEqual(call, ["/api/ha_google_home_bridge/manual_exposure", {confirm: true}]);
});
