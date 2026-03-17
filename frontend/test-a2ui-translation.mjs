/**
 * A2UI v0.9 → v0.8 Translation Layer Test
 *
 * Tests the translation layer against the ACTUAL v0.8 A2uiMessageProcessor
 * from @a2ui/lit to confirm surfaces build without errors.
 *
 * Run: node test-a2ui-translation.mjs
 */

// ── Import the actual v0.8 processor from the installed library ──────────
import { v0_8 } from "@a2ui/lit";
const { Data } = v0_8;
const { A2uiMessageProcessor } = Data;

// ── Copy of translation functions (must match a2ui-surface.tsx) ──────────
const COMPONENT_REF_KEYS = new Set(["child"]);

function convertPropertyValue(key, val) {
  if (val === null || val === undefined) return val;
  if (COMPONENT_REF_KEYS.has(key) && typeof val === "string") return val;
  if (key === "children" && Array.isArray(val)) return { explicitList: val };
  if (typeof val === "string") return { literalString: val };
  if (typeof val === "number") return { literalNumber: val };
  if (typeof val === "boolean") return { literalBoolean: val };
  if (Array.isArray(val)) {
    return val.map((item, i) =>
      typeof item === "object" && item !== null
        ? convertPropertiesObject(item)
        : convertPropertyValue(String(i), item)
    );
  }
  if (typeof val === "object") {
    const obj = val;
    if (key === "action" && "call" in obj) {
      const { call: actionName, ...rest } = obj;
      return { name: actionName, ...rest };
    }
    return val;
  }
  return val;
}

function convertPropertiesObject(props) {
  const result = {};
  for (const [key, val] of Object.entries(props)) {
    result[key] = convertPropertyValue(key, val);
  }
  return result;
}

function objectToValueMaps(obj) {
  return Object.entries(obj).map(([key, val]) => {
    const vm = { key };
    if (val === null || val === undefined) vm.valueString = "";
    else if (typeof val === "string") vm.valueString = val;
    else if (typeof val === "number") vm.valueNumber = val;
    else if (typeof val === "boolean") vm.valueBoolean = val;
    else if (Array.isArray(val)) vm.valueString = JSON.stringify(val);
    else if (typeof val === "object") vm.valueMap = objectToValueMaps(val);
    return vm;
  });
}

function translateV09ToV08(messages) {
  return messages.map((msg) => {
    if ("createSurface" in msg) {
      const cs = msg.createSurface;
      return {
        beginRendering: {
          surfaceId: cs.surfaceId ?? "bancs-surface",
          root: "root",
          styles: cs.theme
            ? Object.fromEntries(
                Object.entries(cs.theme).map(([k, v]) => [`--a2ui-${k}`, v])
              )
            : undefined,
        },
      };
    }
    if ("updateComponents" in msg) {
      const uc = msg.updateComponents;
      const flatComponents = (uc.components ?? []);
      const nestedComponents = flatComponents.map((comp) => {
        const { id, component: componentType, ...properties } = comp;
        const typeName = componentType;
        if (typeName === "Button" && properties.variant === "primary") {
          delete properties.variant;
          properties.primary = true;
        }
        const v08Type = typeName === "ChoicePicker" ? "MultipleChoice" : typeName;
        const v08Props = convertPropertiesObject(properties);
        return { id, component: { [v08Type]: v08Props } };
      });
      return { surfaceUpdate: { surfaceId: uc.surfaceId, components: nestedComponents } };
    }
    if ("updateDataModel" in msg) {
      const udm = msg.updateDataModel;
      const value = udm.value ?? {};
      return { dataModelUpdate: { surfaceId: udm.surfaceId, path: udm.path, contents: objectToValueMaps(value) } };
    }
    if ("deleteSurface" in msg) return msg;
    return msg;
  });
}

// ── Test helpers ─────────────────────────────────────────────────────────
let passed = 0;
let failed = 0;
function assert(condition, label) {
  if (condition) {
    console.log(`  ✅ ${label}`);
    passed++;
  } else {
    console.error(`  ❌ FAIL: ${label}`);
    failed++;
  }
}

function toPlain(value) {
  if (value instanceof Map) {
    return Object.fromEntries(Array.from(value.entries(), ([k, v]) => [k, toPlain(v)]));
  }
  if (Array.isArray(value)) return value.map(toPlain);
  if (typeof value === "object" && value !== null) {
    const obj = {};
    for (const key in value) {
      if (Object.prototype.hasOwnProperty.call(value, key)) obj[key] = toPlain(value[key]);
    }
    return obj;
  }
  return value;
}

// ═══════════════════════════════════════════════════════════════════════════
// TEST 1: Minimal Account Lookup (from a2ui_instructions.py example)
// ═══════════════════════════════════════════════════════════════════════════
console.log("\n═══ TEST 1: Minimal Account Lookup ═══");
{
  const v09Messages = [
    {"createSurface": {
      "surfaceId": "bancs-account-lookup",
      "catalogId": "https://a2ui.org/specification/v0_9/basic_catalog.json",
      "theme": {"primaryColor": "#004C97", "agentDisplayName": "TCS BaNCS"}
    }},
    {"updateComponents": {
      "surfaceId": "bancs-account-lookup",
      "components": [
        {"id": "root",       "component": "Column", "children": ["title","acctNo","submitBtn"]},
        {"id": "title",      "component": "Text",   "text": "Account Lookup", "variant": "h2"},
        {"id": "acctNo",     "component": "TextField",
         "label": "Account Number", "value": {"path": "/form/accountNumber"}, "variant": "shortText"},
        {"id": "submitBtn",  "component": "Button",
         "child": "submitLabel", "variant": "primary", "action": {"call": "submit"}},
        {"id": "submitLabel","component": "Text",   "text": "Search"}
      ]
    }},
    {"updateDataModel": {
      "surfaceId": "bancs-account-lookup",
      "path": "/form",
      "value": {"accountNumber": ""}
    }}
  ];

  const v08Messages = translateV09ToV08(v09Messages);

  // Verify message structure
  assert(v08Messages[0].beginRendering !== undefined, "createSurface → beginRendering");
  assert(v08Messages[0].beginRendering.surfaceId === "bancs-account-lookup", "surfaceId preserved");
  assert(v08Messages[0].beginRendering.root === "root", "root = 'root'");
  assert(v08Messages[0].beginRendering.styles["--a2ui-primaryColor"] === "#004C97", "theme → styles mapping");

  // Verify component structure
  const comps = v08Messages[1].surfaceUpdate.components;
  assert(comps.length === 5, "5 components");

  // Column root
  const rootComp = comps[0];
  assert(rootComp.id === "root", "root component id");
  assert(rootComp.component.Column !== undefined, "Column type nested");
  assert(rootComp.component.Column.children.explicitList !== undefined, "children → explicitList");
  assert(JSON.stringify(rootComp.component.Column.children.explicitList) === '["title","acctNo","submitBtn"]', "children IDs correct");

  // Text
  const titleComp = comps[1];
  assert(titleComp.component.Text !== undefined, "Text type nested");
  assert(titleComp.component.Text.text.literalString === "Account Lookup", "text → {literalString}");
  assert(titleComp.component.Text.variant.literalString === "h2", "variant → {literalString}");

  // TextField
  const tfComp = comps[2];
  assert(tfComp.component.TextField !== undefined, "TextField type nested");
  assert(tfComp.component.TextField.label.literalString === "Account Number", "label → {literalString}");
  assert(tfComp.component.TextField.value.path === "/form/accountNumber", "value path preserved");
  assert(tfComp.component.TextField.variant.literalString === "shortText", "variant → {literalString}");

  // Button
  const btnComp = comps[3];
  assert(btnComp.component.Button !== undefined, "Button type nested");
  assert(btnComp.component.Button.child === "submitLabel", "child stays as plain string ref");
  assert(btnComp.component.Button.action.name === "submit", "action.call → action.name");
  assert(btnComp.component.Button.primary?.literalBoolean === true, "primary:true → {literalBoolean:true}");
  assert(btnComp.component.Button.variant === undefined, "variant removed for primary Button");

  // Button label text
  const labelComp = comps[4];
  assert(labelComp.component.Text.text.literalString === "Search", "submitLabel text correct");

  // Data model
  const dm = v08Messages[2].dataModelUpdate;
  assert(dm.surfaceId === "bancs-account-lookup", "dataModelUpdate surfaceId");
  assert(dm.path === "/form", "dataModelUpdate path");
  assert(dm.contents[0].key === "accountNumber", "ValueMap key");
  assert(dm.contents[0].valueString === "", "ValueMap valueString");

  // ── Now feed to the ACTUAL library processor ──
  console.log("\n  --- Feeding to A2uiMessageProcessor ---");
  const processor = new A2uiMessageProcessor();
  try {
    processor.processMessages(v08Messages);
    const surfaces = processor.getSurfaces();
    assert(surfaces.size === 1, "1 surface created");

    const surface = surfaces.get("bancs-account-lookup");
    assert(surface !== undefined, "surface found by id");
    assert(surface.rootComponentId === "root", "rootComponentId = 'root'");
    assert(surface.components.size === 5, "5 components registered");

    const tree = surface.componentTree;
    assert(tree !== null, "componentTree built (not null)");

    if (tree) {
      const plain = toPlain(tree);
      assert(plain.id === "root", "tree root id = 'root'");
      assert(plain.type === "Column", "tree root type = Column");
      assert(plain.properties.children.length === 3, "Column has 3 children");
      assert(plain.properties.children[0].type === "Text", "first child = Text");
      assert(plain.properties.children[1].type === "TextField", "second child = TextField");
      assert(plain.properties.children[2].type === "Button", "third child = Button");

      // Check Text resolved properties
      const titleNode = plain.properties.children[0];
      assert(titleNode.properties.text.literalString === "Account Lookup", "Text.text resolved");

      // Check Button child resolved
      const btnNode = plain.properties.children[2];
      assert(btnNode.properties.child.type === "Text", "Button child resolved to Text node");
      assert(btnNode.properties.child.properties.text.literalString === "Search", "Button child text = 'Search'");
      assert(btnNode.properties.action.name === "submit", "Button action.name = 'submit'");
    }

    // Check data model (access via surface.dataModel Map, not processor.getData which only works for @default)
    const formData = surface.dataModel.get("form");
    assert(formData instanceof Map, "form data is a Map");
    assert(formData?.get("accountNumber") === "", "data model /form/accountNumber = ''");

    console.log("  ✅ Library processed all messages without error!");
  } catch (err) {
    console.error(`  ❌ LIBRARY ERROR: ${err.message}`);
    console.error(err.stack);
    failed++;
  }
}

// ═══════════════════════════════════════════════════════════════════════════
// TEST 2: Phone Update Form (from mandatory example in a2ui_instructions.py)
// ═══════════════════════════════════════════════════════════════════════════
console.log("\n═══ TEST 2: Phone Update Form ═══");
{
  const v09Messages = [
    {"createSurface":{"surfaceId":"bancs-phone-update","catalogId":"https://a2ui.org/specification/v0_9/basic_catalog.json","theme":{"primaryColor":"#004C97","agentDisplayName":"TCS BaNCS"}}},
    {"updateComponents":{"surfaceId":"bancs-phone-update","components":[
      {"id":"root","component":"Column","children":["title","info","phoneField","submitBtn"]},
      {"id":"title","component":"Text","text":"Update Phone Number","variant":"h2"},
      {"id":"info","component":"Text","text":"Customer ID: 100205 | Current: 7878987678"},
      {"id":"phoneField","component":"TextField","label":"New Phone Number","value":{"path":"/form/newPhone"},"variant":"shortText"},
      {"id":"submitBtn","component":"Button","child":"submitLabel","variant":"primary","action":{"call":"submit"}},
      {"id":"submitLabel","component":"Text","text":"Update"}
    ]}},
    {"updateDataModel":{"surfaceId":"bancs-phone-update","path":"/form","value":{"newPhone":"","customerId":"100205"}}}
  ];

  const v08 = translateV09ToV08(v09Messages);
  const processor = new A2uiMessageProcessor();
  try {
    processor.processMessages(v08);
    const surface = processor.getSurfaces().get("bancs-phone-update");
    assert(surface !== undefined, "phone-update surface created");
    assert(surface.componentTree !== null, "componentTree built");

    const tree = toPlain(surface.componentTree);
    assert(tree.type === "Column", "root = Column");
    assert(tree.properties.children.length === 4, "4 children (title, info, phone, btn)");
    assert(tree.properties.children[1].properties.text.literalString === "Customer ID: 100205 | Current: 7878987678", "info text");
    assert(tree.properties.children[2].type === "TextField", "phoneField = TextField");

    const formData = surface.dataModel.get("form");
    assert(formData instanceof Map, "form data is a Map");
    assert(formData?.get("newPhone") === "", "newPhone = ''");
    assert(formData?.get("customerId") === "100205", "customerId = '100205'");

    console.log("  ✅ Phone update form processed!");
  } catch (err) {
    console.error(`  ❌ LIBRARY ERROR: ${err.message}`);
    failed++;
  }
}

// ═══════════════════════════════════════════════════════════════════════════
// TEST 3: Complex Form with CheckBox and DateTimeInput
// ═══════════════════════════════════════════════════════════════════════════
console.log("\n═══ TEST 3: Complex Form (CheckBox, DateTimeInput) ═══");
{
  const v09Messages = [
    {"createSurface":{"surfaceId":"bancs-txn-search","theme":{"primaryColor":"#004C97"}}},
    {"updateComponents":{"surfaceId":"bancs-txn-search","components":[
      {"id":"root","component":"Column","children":["heading","row1","activeOnly","fromDate","searchBtn"]},
      {"id":"heading","component":"Text","text":"Transaction Search","variant":"h1"},
      {"id":"row1","component":"Row","children":["acctField","typeField"]},
      {"id":"acctField","component":"TextField","label":"Account No","value":{"path":"/form/acctNo"}},
      {"id":"typeField","component":"TextField","label":"Type","value":{"path":"/form/type"}},
      {"id":"activeOnly","component":"CheckBox","label":"Active only","value":{"path":"/form/activeOnly"}},
      {"id":"fromDate","component":"DateTimeInput","label":"From Date","value":{"path":"/form/fromDate"},"enableDate":true},
      {"id":"searchBtn","component":"Button","child":"searchLabel","variant":"primary","action":{"call":"search"}},
      {"id":"searchLabel","component":"Text","text":"Search Transactions"}
    ]}},
    {"updateDataModel":{"surfaceId":"bancs-txn-search","path":"/form","value":{"acctNo":"","type":"","activeOnly":false,"fromDate":""}}}
  ];

  const v08 = translateV09ToV08(v09Messages);
  const processor = new A2uiMessageProcessor();
  try {
    processor.processMessages(v08);
    const surface = processor.getSurfaces().get("bancs-txn-search");
    assert(surface !== undefined, "txn-search surface created");
    assert(surface.componentTree !== null, "componentTree built");

    const tree = toPlain(surface.componentTree);
    assert(tree.type === "Column", "root = Column");
    assert(tree.properties.children.length === 5, "5 children");

    // Row with 2 children
    const row = tree.properties.children[1];
    assert(row.type === "Row", "row1 = Row");
    assert(row.properties.children.length === 2, "Row has 2 children");
    assert(row.properties.children[0].type === "TextField", "first in row = TextField");
    assert(row.properties.children[1].type === "TextField", "second in row = TextField");

    // CheckBox
    const cb = tree.properties.children[2];
    assert(cb.type === "CheckBox", "activeOnly = CheckBox");
    assert(cb.properties.label.literalString === "Active only", "CheckBox label");
    assert(cb.properties.value.path === "/form/activeOnly", "CheckBox value path");

    // DateTimeInput
    const dt = tree.properties.children[3];
    assert(dt.type === "DateTimeInput", "fromDate = DateTimeInput");
    assert(dt.properties.value.path === "/form/fromDate", "DateTimeInput value path");

    // Button
    const btn = tree.properties.children[4];
    assert(btn.type === "Button", "searchBtn = Button");
    assert(btn.properties.action.name === "search", "action.name = 'search'");

    // Data
    const formData = surface.dataModel.get("form");
    assert(formData instanceof Map, "form data is a Map");
    assert(formData?.get("activeOnly") === false, "activeOnly = false");

    console.log("  ✅ Complex form processed!");
  } catch (err) {
    console.error(`  ❌ LIBRARY ERROR: ${err.message}`);
    console.error(err.stack);
    failed++;
  }
}

// ═══════════════════════════════════════════════════════════════════════════
// TEST 4: Results Display with Card + List
// ═══════════════════════════════════════════════════════════════════════════
console.log("\n═══ TEST 4: Results with Card + List ═══");
{
  const v09Messages = [
    {"createSurface":{"surfaceId":"bancs-results","theme":{"primaryColor":"#004C97"}}},
    {"updateComponents":{"surfaceId":"bancs-results","components":[
      {"id":"root","component":"Column","children":["heading","resultList"]},
      {"id":"heading","component":"Text","text":"Search Results","variant":"h2"},
      {"id":"resultList","component":"List","children":["card1","card2"]},
      {"id":"card1","component":"Card","child":"card1Col"},
      {"id":"card1Col","component":"Column","children":["card1Title","card1Balance"]},
      {"id":"card1Title","component":"Text","text":"Account: 1001234"},
      {"id":"card1Balance","component":"Text","text":"Balance: $5,000.00"},
      {"id":"card2","component":"Card","child":"card2Col"},
      {"id":"card2Col","component":"Column","children":["card2Title","card2Balance"]},
      {"id":"card2Title","component":"Text","text":"Account: 1001235"},
      {"id":"card2Balance","component":"Text","text":"Balance: $12,500.00"}
    ]}},
    {"updateDataModel":{"surfaceId":"bancs-results","path":"/","value":{}}}
  ];

  const v08 = translateV09ToV08(v09Messages);
  const processor = new A2uiMessageProcessor();
  try {
    processor.processMessages(v08);
    const surface = processor.getSurfaces().get("bancs-results");
    assert(surface !== undefined, "results surface created");
    assert(surface.componentTree !== null, "componentTree built");

    const tree = toPlain(surface.componentTree);
    assert(tree.type === "Column", "root = Column");

    const list = tree.properties.children[1];
    assert(list.type === "List", "resultList = List");
    assert(list.properties.children.length === 2, "List has 2 cards");
    assert(list.properties.children[0].type === "Card", "first item = Card");
    assert(list.properties.children[1].type === "Card", "second item = Card");

    // Deep into card
    const card1 = list.properties.children[0];
    assert(card1.properties.child.type === "Column", "Card child = Column");
    assert(card1.properties.child.properties.children[0].properties.text.literalString === "Account: 1001234", "card1 title");
    assert(card1.properties.child.properties.children[1].properties.text.literalString === "Balance: $5,000.00", "card1 balance");

    console.log("  ✅ Card + List results processed!");
  } catch (err) {
    console.error(`  ❌ LIBRARY ERROR: ${err.message}`);
    console.error(err.stack);
    failed++;
  }
}

// ═══════════════════════════════════════════════════════════════════════════
// TEST 5: Edge cases
// ═══════════════════════════════════════════════════════════════════════════
console.log("\n═══ TEST 5: Edge Cases ═══");
{
  // Test convertPropertyValue edge cases
  assert(convertPropertyValue("child", "someRef") === "someRef", "child stays string");
  const childrenResult = convertPropertyValue("children", ["a", "b"]);
  assert(childrenResult.explicitList !== undefined, "children → explicitList");
  assert(convertPropertyValue("text", "Hello").literalString === "Hello", "text string → literalString");
  assert(convertPropertyValue("count", 42).literalNumber === 42, "number → literalNumber");
  assert(convertPropertyValue("active", true).literalBoolean === true, "boolean → literalBoolean");
  assert(convertPropertyValue("x", null) === null, "null passthrough");
  assert(convertPropertyValue("x", undefined) === undefined, "undefined passthrough");

  // Path binding passthrough
  const pathVal = convertPropertyValue("value", { path: "/form/x" });
  assert(pathVal.path === "/form/x", "path binding passthrough");

  // Action call → name
  const actionVal = convertPropertyValue("action", { call: "submit" });
  assert(actionVal.name === "submit", "action.call → action.name");
  assert(actionVal.call === undefined, "call key removed");

  // Action with context
  const actionCtx = convertPropertyValue("action", { call: "update", context: { id: "123" } });
  assert(actionCtx.name === "update", "action with context: name");
  assert(actionCtx.context.id === "123", "action with context: context preserved");

  // objectToValueMaps
  const vm = objectToValueMaps({ name: "Alice", age: 30, active: true });
  assert(vm[0].key === "name" && vm[0].valueString === "Alice", "ValueMap string");
  assert(vm[1].key === "age" && vm[1].valueNumber === 30, "ValueMap number");
  assert(vm[2].key === "active" && vm[2].valueBoolean === true, "ValueMap boolean");

  // Nested data
  const vmNested = objectToValueMaps({ user: { name: "Bob" } });
  assert(vmNested[0].key === "user", "nested ValueMap key");
  assert(vmNested[0].valueMap[0].key === "name", "nested ValueMap inner key");
  assert(vmNested[0].valueMap[0].valueString === "Bob", "nested ValueMap inner value");

  console.log("  ✅ Edge cases passed!");
}

// ═══════════════════════════════════════════════════════════════════════════
// TEST 6: deleteSurface
// ═══════════════════════════════════════════════════════════════════════════
console.log("\n═══ TEST 6: deleteSurface ═══");
{
  const processor = new A2uiMessageProcessor();
  const v09 = [
    {"createSurface":{"surfaceId":"temp-surface"}},
    {"updateComponents":{"surfaceId":"temp-surface","components":[
      {"id":"root","component":"Text","text":"Temporary"}
    ]}},
    {"updateDataModel":{"surfaceId":"temp-surface","path":"/","value":{}}}
  ];
  processor.processMessages(translateV09ToV08(v09));
  assert(processor.getSurfaces().size === 1, "surface exists before delete");

  processor.processMessages(translateV09ToV08([{"deleteSurface":{"surfaceId":"temp-surface"}}]));
  assert(processor.getSurfaces().size === 0, "surface deleted");
  console.log("  ✅ deleteSurface works!");
}

// ═══════════════════════════════════════════════════════════════════════════
// SUMMARY
// ═══════════════════════════════════════════════════════════════════════════
console.log("\n" + "═".repeat(60));
console.log(`  RESULTS: ${passed} passed, ${failed} failed`);
console.log("═".repeat(60));
process.exit(failed > 0 ? 1 : 0);
