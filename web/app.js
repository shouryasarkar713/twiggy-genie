"use strict";
// All server text is inserted with textContent, never as HTML.
const $ = (sel) => document.querySelector(sel);
const DIETS = ["nonveg", "eggetarian", "veg", "jain"];
const ALLERGENS = ["peanut", "tree_nut", "dairy", "gluten", "soy", "egg", "shellfish"];
let token = sessionStorage.getItem("token");
let signingUp = false, busy = false, user = null, trackAbort = null;
let conversation = sessionStorage.getItem("conversation") || newConversation();

function newConversation() {
  const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
  sessionStorage.setItem("conversation", id);
  return id;
}

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  Object.assign(node, props);
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
}

async function api(path, { method = "GET", body } = {}) {
  const headers = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body) headers["Content-Type"] = "application/json";
  const init = { method, headers, body: body && JSON.stringify(body) };
  // one key per change: when no reply arrives, asking once more cannot do it twice
  const keyed = method !== "GET" && /^\/(cart|orders)\b/.test(path);
  if (keyed) headers["Idempotency-Key"] = Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
  const send = () => fetch(`/api${path}`, init);
  const response = await (keyed ? send().catch(send) : send());
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && token) signOut();
    const issues = data.error?.details?.issues?.map((i) => `${i.field}: ${i.problem}`).join("; ");
    throw new Error(issues || data.error?.message || `Request failed (${response.status})`);
  }
  return data;
}

async function readEvents(response, onEvent) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop();
    for (const part of parts) if (part.startsWith("data: ")) onEvent(JSON.parse(part.slice(6)));
  }
}

// ---------- auth ----------
async function setupForms() {
  const { cities } = await api("/cities");
  for (const select of document.querySelectorAll("select[name=city]")) select.replaceChildren(...cities.map((c) => el("option", { value: c, textContent: c })));
  for (const select of document.querySelectorAll("select[name=diet]")) select.replaceChildren(...DIETS.map((d) => el("option", { value: d, textContent: d })));
  for (const box of document.querySelectorAll("[data-allergens]")) {
    box.replaceChildren(...ALLERGENS.map((a) => el("label", {}, el("input", { type: "checkbox", name: "allergen", value: a }), a.replace("_", " "))));
  }
}

function formProfile(form) {
  const data = new FormData(form);
  return { name: data.get("name"), city: data.get("city"), address: data.get("address") || null, diet: data.get("diet"),
    allergens: data.getAll("allergen"), budget: Number(data.get("budget")) };
}

$("#auth-switch").onclick = () => {
  signingUp = !signingUp;
  $("#signup-fields").hidden = !signingUp;
  $("#auth-form [name=name]").required = signingUp;
  $("#auth-title").textContent = $("#auth-submit").textContent = signingUp ? "Create account" : "Sign in";
  $("#auth-switch").textContent = signingUp ? "Have an account? Sign in" : "New here? Create an account";
  $("#auth-error").textContent = "";
};

$("#auth-form").onsubmit = async (event) => {
  event.preventDefault();
  const form = event.target, data = new FormData(form);
  const body = { email: data.get("email"), password: data.get("password"), ...(signingUp ? formProfile(form) : {}) };
  $("#auth-submit").disabled = true;
  try {
    const result = await api(signingUp ? "/auth/register" : "/auth/login", { method: "POST", body });
    token = result.token;
    sessionStorage.setItem("token", token);
    conversation = newConversation();
    form.reset();
    await start();
  } catch (error) {
    $("#auth-error").textContent = error.message;
  } finally {
    $("#auth-submit").disabled = false;
  }
};

function signOut() {
  Voice.stopSpeaking();
  sessionStorage.clear();
  location.reload();
}
$("#logout").onclick = signOut;

// ---------- chat ----------
function addMessage(kind, text) {
  const node = el("div", { className: `msg ${kind}`, textContent: text });
  $("#messages").append(node);
  $("#messages").scrollTop = $("#messages").scrollHeight;
  return node;
}

async function send(text) {
  if (busy || !text.trim()) return;
  busy = true;
  $("#send").disabled = true;
  document.querySelectorAll(".confirm").forEach((n) => n.remove());
  addMessage("user", text);
  const trace = el("div", { className: "trace" });
  $("#messages").append(trace);
  const reply = addMessage("bot", "…");
  let answer = "", last = null;
  try {
    const response = await fetch("/api/genie/chat", {
      method: "POST", headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, conversation_id: conversation }),
    });
    if (response.status === 401) return signOut();
    if (!response.ok) throw new Error(`Request failed (${response.status})`);
    await readEvents(response, (e) => {
      if (e.type === "tool_call") {
        last = el("div", {}, "→ ", el("code", { textContent: `${e.name}(${JSON.stringify(e.args)})` }));
        trace.append(last);
      } else if (e.type === "tool_result" && last) {
        last.append(el("span", { className: e.ok ? "" : "fail", textContent: ` ⇒ ${e.summary}` }));
      } else if (e.type === "text") {
        answer += e.delta;
        reply.textContent = answer.replaceAll("**", ""); // replies are shown as plain text; drop Markdown bold marks
      } else if (e.type === "replace") { // a preview is waiting: only the server-written summary stays
        answer = e.text;
        reply.textContent = answer.replaceAll("**", "");
      } else if (e.type === "cart") renderCart(e.cart);
      else if (e.type === "order") track(e.order.id);
      else if (["notice", "error", "restriction"].includes(e.type)) addMessage("note", e.message);
      else if (e.type === "done" && e.awaiting_confirmation) {
        $("#messages").append(el("div", { className: "confirm" },
          el("button", { className: "primary", type: "button", textContent: "Yes, place it", onclick: () => send("yes") }),
          el("button", { type: "button", textContent: "No", onclick: () => send("no") })));
      }
      $("#messages").scrollTop = $("#messages").scrollHeight;
    });
    Voice.reply(reply, answer); // only once the reply is complete, never fragment by fragment
  } catch (error) {
    addMessage("note", `${error.message}. Check your cart and orders before retrying.`);
  } finally {
    if (!answer) reply.remove();
    busy = false;
    $("#send").disabled = false;
    refreshCart();
  }
}

$("#composer").onsubmit = (event) => {
  event.preventDefault();
  if (busy) return;
  const input = $("#input"), text = input.value;
  input.value = "";
  send(text);
};

// ---------- cart ----------
async function cartAction(action) {
  try {
    renderCart(await action());
  } catch (error) {
    addMessage("note", error.message);
  }
}

let shownCart = "";

function renderCart(cart) {
  const box = $("#cart");
  const snapshot = JSON.stringify(cart);
  if (snapshot === shownCart && box.childElementCount) return;
  shownCart = snapshot;
  if (!cart.items.length) return box.replaceChildren(el("p", { className: "muted", textContent: "Empty. Ask Genie for something." }));
  const set = (item, quantity) => cartAction(() => api(`/cart/items/${item.dish_id}`, { method: "PUT", body: { quantity } }));
  const money = (label, value) => el("div", { className: "row muted" }, el("span", { textContent: label }), el("span", { textContent: `₹${value}` }));
  box.replaceChildren(
    el("h3", { textContent: cart.restaurant.name }),
    ...cart.items.map((i) => el("div", { className: "row" },
      el("span", { textContent: `${i.name} · ₹${i.line_total}` }),
      el("span", { className: "qty" },
        el("button", { type: "button", textContent: "−", ariaLabel: `One less ${i.name}`, onclick: () => set(i, i.quantity - 1) }),
        el("span", { textContent: String(i.quantity) }),
        el("button", { type: "button", textContent: "+", ariaLabel: `One more ${i.name}`, disabled: i.quantity >= 20, onclick: () => set(i, i.quantity + 1) })))),
    money("Items", cart.subtotal), money("Delivery", cart.delivery_fee), money("Platform fee", cart.platform_fee), money("GST", cart.gst),
    el("div", { className: "row" }, el("strong", { textContent: `Total · ${cart.eta_minutes} min` }), el("strong", { textContent: `₹${cart.total}` })),
    ...cart.warnings.map((w) => el("p", { className: "warn", textContent: w })),
    el("div", { className: "row" },
      el("button", { type: "button", textContent: "Clear", onclick: () => cartAction(() => api("/cart", { method: "DELETE" })) }),
      el("button", { type: "button", className: "primary", textContent: "Review order", onclick: () => { show("chat"); send("checkout"); } })));
}

async function refreshCart() {
  if (token) await api("/cart").then(renderCart).catch(() => {});
}

// ---------- order tracking (server-sent events) ----------
async function track(orderId) {
  trackAbort?.abort();
  trackAbort = new AbortController();
  let previous = null;
  try {
    const response = await fetch(`/api/orders/${orderId}/events`, { headers: { Authorization: `Bearer ${token}` }, signal: trackAbort.signal });
    if (!response.ok) return;
    await readEvents(response, (order) => {
      $("#tracker").hidden = false;
      const label = (s) => s.replaceAll("_", " ").toLowerCase();
      $("#tracking").replaceChildren(
        el("h3", { textContent: `${order.restaurant_name} · ₹${order.total}` }),
        el("p", { className: order.status === "DELIVERED" ? "good" : "muted",
          textContent: order.minutes_remaining ? `${label(order.status)}, about ${order.minutes_remaining} min left` : label(order.status) }),
        el("ol", { className: "timeline" }, ...order.timeline.map((t) => el("li", { textContent: `${label(t.status)} · ${new Date(t.at * 1000).toLocaleTimeString()}` }))),
        ...(order.cancellable ? [el("button", { type: "button", textContent: "Cancel order", onclick: async () => {
          try { await api(`/orders/${order.id}/cancel`, { method: "POST", body: {} }); } catch (error) { addMessage("note", error.message); }
        } })] : []));
      if (previous && previous !== order.status) addMessage("note", `Order update: ${order.restaurant_name} order is now ${label(order.status)}.`);
      previous = order.status;
    });
  } catch (error) {
    if (error.name !== "AbortError") addMessage("note", "Lost the live order connection. Ask “track my order” for the status.");
  }
}

// ---------- suggestions ----------
async function loadSuggestions() {
  try {
    const data = await api("/suggestions");
    const period = data.period.replaceAll("_", " ");
    $("#suggestions").hidden = false;
    $("#suggestions-title").textContent = `Suggested for ${period} (${data.suggestions.length})`;
    const weather = data.weather
      ? `${data.city}: ${Math.round(data.weather.temperature_c)}°C, ${data.weather.condition} (Open-Meteo)`
      : `${data.city}: weather is unavailable, so these are by time of day only`;
    $("#suggestions-context").textContent = `${data.local_time} local time. ${weather}.`;
    $("#suggestion-list").replaceChildren(...data.suggestions.map((d) => el("div", { className: "row" },
      el("span", {}, `${d.name} · ${d.restaurant_name} · ₹${d.price}`, el("br"), el("span", { className: "muted", textContent: d.reasons.join("; ") })),
      el("button", { type: "button", textContent: "Add", ariaLabel: `Add ${d.name} to cart`, onclick: () => addSuggestion(d.dish_id) }))));
    if (!data.suggestions.length) $("#suggestion-list").replaceChildren(el("p", { className: "muted", textContent: data.note }));
  } catch {
    $("#suggestions").hidden = true; // suggestions are optional; the rest of the page works without them
  }
}

async function addSuggestion(dishId, replace = false) {
  $("#suggestion-error").textContent = "";
  try {
    renderCart(await api("/cart/items", { method: "POST", body: { dish_id: dishId, quantity: 1, replace_other_restaurant: replace } }));
  } catch (error) {
    if (!replace && error.message.startsWith("Your cart has items from") && confirm(error.message)) return addSuggestion(dishId, true);
    $("#suggestion-error").textContent = error.message;
  }
}

// ---------- browse ----------
async function search() {
  const params = new URLSearchParams();
  for (const [key, value] of new FormData($("#search"))) if (value) params.set(key, key === "veg_only" ? "true" : value);
  $("#browse-error").textContent = "";
  $("#results").replaceChildren(el("p", { className: "muted", textContent: "Loading…" }));
  try {
    const { restaurants } = await api(`/restaurants?${params}`);
    $("#results").replaceChildren(...restaurants.map(restaurantCard));
    if (!restaurants.length) $("#results").replaceChildren(el("p", { className: "muted", textContent: "No open restaurant matches those filters and your diet and allergies." }));
  } catch (error) {
    $("#results").replaceChildren();
    $("#browse-error").textContent = error.message;
  }
}

async function browseAdd(dishId, replace = false) {
  try {
    renderCart(await api("/cart/items", { method: "POST", body: { dish_id: dishId, quantity: 1, replace_other_restaurant: replace } }));
    $("#browse-error").textContent = "";
  } catch (error) {
    if (!replace && error.message.startsWith("Your cart has items from") && confirm(error.message)) return browseAdd(dishId, true);
    $("#browse-error").textContent = error.message;
    $("#browse-error").scrollIntoView({ block: "nearest" });
  }
}

function restaurantCard(r) {
  const dishes = el("div", {}, ...r.matching_dishes.map(dishRow));
  return el("div", { className: "card" },
    el("h3", { textContent: r.name }),
    el("p", { className: "muted", textContent: `${r.cuisine} · ★ ${r.rating} · ${r.distance_km} km · from ${r.fastest_eta_minutes} min` }),
    dishes,
    el("button", { type: "button", textContent: "Full menu", onclick: async () => {
      try { dishes.replaceChildren(...(await api(`/restaurants/${r.id}/menu?only_safe=true`)).dishes.map(dishRow)); }
      catch (error) { $("#browse-error").textContent = error.message; }
    } }), " ",
    el("button", { type: "button", textContent: "Start group order", onclick: () => startGroup(r.id) }));
}

function dishRow(d) {
  return el("div", { className: "row" },
    el("span", { textContent: `${d.name} · ₹${d.price} · spice ${d.spice_level}` }),
    el("button", { type: "button", textContent: "Add", onclick: () => browseAdd(d.id) }));
}

// Group orders live on their own page; this starts one and lists the ones you host.
async function startGroup(restaurantId) {
  try {
    const { group, invite } = await api("/group-orders", { method: "POST", body: { restaurant_id: restaurantId } });
    sessionStorage.setItem(`invite:${group.id}`, invite);
    location.href = `/group?id=${encodeURIComponent(group.id)}`;
  } catch (error) {
    $("#browse-error").textContent = error.message;
  }
}

async function loadGroups() {
  const { groups } = await api("/group-orders");
  const live = groups.filter((g) => g.status === "OPEN" || g.status === "CLOSED" || g.status === "PLACED").slice(0, 3);
  $("#my-groups").replaceChildren(...live.map((g) => el("p", {},
    el("a", { href: `/group?id=${encodeURIComponent(g.id)}`, textContent: `Group order at ${g.restaurant_name} (${g.status.toLowerCase()})` }))));
}

$("#search").onsubmit = (event) => { event.preventDefault(); search(); };
// ---------- AI connection ----------
const aiSay = (text) => { $("#ai-message").textContent = text; };

async function showPlanner() {
  const status = await api("/genie/status");
  $("#planner").hidden = false;
  $("#planner").textContent = status.planner === "llm" ? `AI: ${status.provider === "claude_cli" ? "Claude CLI, " : ""}${status.model}`
    : status.planner === "rules" ? "Offline rule planner (not AI)" : "AI unavailable";
  $("#ai-current").textContent = status.planner === "llm"
    ? `Now answering: ${status.provider}, ${status.model} (${status.source === "user" ? "your connection" : "this server's setting"}).`
    : status.planner === "rules" ? "No AI model: the offline rule planner is on." : `AI unavailable: ${status.problem}`;
}

async function testProvider(provider) {
  aiSay("Testing with one small real request…");
  const result = await api(`/ai/connections/${provider}/test`, { method: "POST" });
  aiSay(result.ok ? `Connected. ${result.model} answered in ${(result.latency_ms / 1000).toFixed(1)} s.` : `Not working: ${result.problem}`);
}

const aiAction = async (work) => {
  try { await work(); }
  catch (error) { aiSay(error.message); }
};

function renderConnections(data) {
  const rows = data.connections.map((c) => el("div", { className: "row" },
    el("span", { textContent: `${c.provider} · ${c.model}${c.hint ? ` · key ending ${c.hint}` : ""}${c.active ? " · in use" : ""}` }),
    el("span", {},
      el("button", { type: "button", textContent: "Use", disabled: c.active, onclick: () => aiAction(async () => {
        await api("/ai/active", { method: "PUT", body: { provider: c.provider } }); await loadAI(); }) }), " ",
      el("button", { type: "button", textContent: "Test", onclick: () => aiAction(() => testProvider(c.provider)) }), " ",
      el("button", { type: "button", textContent: "Disconnect", onclick: () => aiAction(async () => {
        await api(`/ai/connections/${c.provider}`, { method: "DELETE" }); await loadAI(); aiSay("Disconnected. Your account and orders are unchanged."); }) }))));
  if (data.connections.some((c) => c.active)) rows.push(el("button", { type: "button", textContent: "Use the server's setting instead", onclick: () => aiAction(async () => {
    await api("/ai/active", { method: "PUT", body: { provider: null } }); await loadAI(); }) }));
  $("#ai-connections").replaceChildren(...rows);
}

async function loadAI() {
  const data = await api("/ai");
  renderConnections(data);
  await showPlanner();
  const select = $("#ai-key").elements.provider;
  if (!select.options.length) {
    select.replaceChildren(...data.providers.filter((p) => p.name !== "claude_cli").map((p) => new Option(p.name, p.name)));
  }
  try {
    const claude = await api("/ai/claude");
    const ready = claude.enabled && claude.logged_in;
    $("#ai-claude-status").textContent = ready ? `Claude Code ${claude.version}, signed in (${claude.plan} plan).` : `Not available: ${claude.problem}.`;
    $("#ai-claude").hidden = !ready;
    if (ready && !$("#ai-claude-model").options.length) $("#ai-claude-model").replaceChildren(...claude.models.map((m) => new Option(m, m)));
  } catch (error) {
    $("#ai-claude-status").textContent = error.message;
  }
}

async function connectClaude() {
  await api("/ai/connections/claude_cli", { method: "PUT", body: { model: $("#ai-claude-model").value } });
}
$("#ai-claude-use").onclick = () => aiAction(async () => {
  await connectClaude();
  await api("/ai/active", { method: "PUT", body: { provider: "claude_cli" } });
  await loadAI();
  await testProvider("claude_cli");
});
$("#ai-claude-test").onclick = () => aiAction(async () => { await connectClaude(); await testProvider("claude_cli"); await loadAI(); });

$("#ai-key").onsubmit = (event) => {
  event.preventDefault();
  const form = event.target.elements, provider = form.provider.value;
  aiAction(async () => {
    await api(`/ai/connections/${provider}`, { method: "PUT", body: { model: form.model.value.trim(), api_key: form.api_key.value.trim() || null } });
    form.api_key.value = "";
    await api("/ai/active", { method: "PUT", body: { provider } });
    await loadAI();
    await testProvider(provider);
  });
};

// ---------- account ----------
async function loadAccount() {
  user = await api("/me");
  const form = $("#profile");
  for (const key of ["name", "city", "address", "diet"]) form.elements[key].value = user[key];
  form.elements.budget.value = user.default_budget;
  for (const box of form.querySelectorAll("[name=allergen]")) box.checked = user.allergens.includes(box.value);
  $("#mcp-url").textContent = `${location.origin}/mcp`;
  const { orders } = await api("/orders");
  $("#history").replaceChildren(...orders.map((o) => el("div", { className: "row" },
    el("span", { textContent: `${o.restaurant_name}: ${o.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")}` }),
    el("span", { textContent: `₹${o.total} · ${o.status.toLowerCase()}` }))));
  if (!orders.length) $("#history").replaceChildren(el("p", { className: "muted", textContent: "No orders yet." }));
  return orders;
}

$("#profile").onsubmit = async (event) => {
  event.preventDefault();
  const body = formProfile(event.target);
  if (body.city === user.city) delete body.city;
  if (body.address === user.address) delete body.address;
  // Keep allergies the checkboxes do not list (for example fish or sesame).
  body.allergens = [...body.allergens, ...user.allergens.filter((a) => !ALLERGENS.includes(a))];
  try {
    await api("/me", { method: "PATCH", body });
    await loadAccount();
    $("#profile-status").textContent = "Saved";
    refreshCart();
    loadSuggestions();
  } catch (error) {
    $("#profile-status").textContent = error.message;
  }
};

$("#copy-token").onclick = async (event) => {
  await navigator.clipboard.writeText(token);
  event.target.textContent = "Copied";
};

// ---------- navigation ----------
function show(view) {
  for (const section of document.querySelectorAll(".view")) section.hidden = section.id !== `view-${view}`;
  for (const tab of document.querySelectorAll(".tab[data-view]")) tab.classList.toggle("active", tab.dataset.view === view);
  if (view === "browse" && !$("#results").children.length) search();
  if (view === "browse") loadGroups().catch((e) => { $("#browse-error").textContent = e.message; });
  if (view === "account") {
    loadAccount().catch((e) => { $("#profile-status").textContent = e.message; });
    loadAI().catch((e) => { aiSay(e.message); });
  }
}
for (const tab of document.querySelectorAll(".tab[data-view]")) tab.onclick = () => show(tab.dataset.view);

async function start() {
  if (!token) {
    $("#auth").hidden = false;
    return;
  }
  const orders = await loadAccount();
  $("#auth").hidden = true;
  $("#app").hidden = $("#nav").hidden = false;
  await showPlanner();
  $("#chips").replaceChildren(...["Something spicy under ₹300", "Suggest something", "My usual", "Show my cart", "Track my order", "Fastest dinner?"]
    .map((text) => el("button", { type: "button", textContent: text, onclick: () => send(text) })));
  addMessage("bot", `Hi ${user.name}! Tell me what you'd like. I only order after you say yes.`);
  refreshCart();
  loadSuggestions();
  setInterval(refreshCart, 5000); // picks up changes made by other MCP clients
  const active = orders.find((o) => o.cancellable || o.status === "OUT_FOR_DELIVERY");
  if (active) track(active.id);
}

Voice.setup();
setupForms().then(start).catch((error) => {
  $("#auth").hidden = false;
  $("#auth-error").textContent = error.message;
});
