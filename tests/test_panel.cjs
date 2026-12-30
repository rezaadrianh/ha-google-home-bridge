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
vm.runInNewContext(
  readFileSync(path.join(__dirname, "../custom_components/ha_google_home_bridge/panel.js"), "utf8"),
  {
    HTMLElement: Element, document: {createElement: (tag) => new Element(tag)},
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
