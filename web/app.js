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
  const response = await fetch(`/api${path}`, { method, headers, body: body && JSON.stringify(body) });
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
    if (answer && $("#speak").checked && window.speechSynthesis) speechSynthesis.speak(new SpeechSynthesisUtterance(answer));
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

function setupVoice() {
  if (window.speechSynthesis) $("#speak-row").hidden = false;
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Recognition) return;
  const mic = $("#mic");
  mic.hidden = false;
  mic.onclick = () => {
    const recognition = new Recognition();
    recognition.lang = "en-IN";
    recognition.onresult = (e) => { $("#input").value = e.results[0][0].transcript; $("#input").focus(); };
    recognition.onerror = (e) => addMessage("note", `Voice input failed: ${e.error}`);
    recognition.onend = () => mic.classList.remove("listening");
    mic.classList.add("listening");
    recognition.start();
  };
}

// ---------- cart ----------
async function cartAction(action) {
  try {
    renderCart(await action());
  } catch (error) {
    addMessage("note", error.message);
  }
}

function renderCart(cart) {
  const box = $("#cart");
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
    el("button", { type: "button", textContent: "Start group order", onclick: async () => {
      try { showGroup(await api("/groups", { method: "POST", body: { restaurant_id: r.id } })); }
      catch (error) { $("#browse-error").textContent = error.message; }
    } }));
}

function dishRow(d) {
  return el("div", { className: "row" },
    el("span", { textContent: `${d.name} · ₹${d.price} · spice ${d.spice_level}` }),
    el("button", { type: "button", textContent: "Add", onclick: () => browseAdd(d.id) }));
}

async function showGroup(group) {
  const fail = (error) => { $("#browse-error").textContent = error.message; };
  const menu = group.status === "OPEN" ? (await api(`/restaurants/${group.restaurant_id}/menu?only_safe=true`)).dishes : [];
  const select = el("select", { ariaLabel: "Dish" }, ...menu.map((d) => el("option", { value: d.id, textContent: `${d.name} · ₹${d.price}` })));
  $("#group").replaceChildren(el("div", { className: "card" },
    el("h3", { textContent: `Group order ${group.code} · ${group.restaurant_name} (${group.status.toLowerCase()})` }),
    el("p", { className: "muted", textContent: `Share the code, or this link: ${location.origin}/?group=${group.code}` }),
    ...group.items.map((i) => el("div", { className: "row" }, el("span", { textContent: `${i.member}: ${i.quantity} × ${i.name}` }), el("span", { textContent: `₹${i.unit_price * i.quantity}` }))),
    group.status === "OPEN" ? el("div", { className: "filters" }, select,
      el("button", { type: "button", textContent: "Add mine", onclick: () => api(`/groups/${group.code}/items`, { method: "POST", body: { dish_id: select.value, quantity: 1 } }).then(showGroup).catch(fail) }),
      el("button", { type: "button", textContent: "Refresh", onclick: () => api(`/groups/${group.code}`).then(showGroup).catch(fail) }),
      el("button", { type: "button", className: "primary", textContent: "Move to my cart (host)", onclick: async () => {
        try {
          const result = await api(`/groups/${group.code}/checkout`, { method: "POST" });
          renderCart(result.cart);
          await showGroup(await api(`/groups/${group.code}`));
          if (result.skipped.length) fail(new Error(`Skipped: ${result.skipped.map((s) => s.reason).join(" ")}`));
        } catch (error) { fail(error); }
      } })) : null));
}

$("#search").onsubmit = (event) => { event.preventDefault(); search(); };
$("#join").onsubmit = (event) => {
  event.preventDefault();
  const code = new FormData(event.target).get("code").trim();
  if (code) api(`/groups/${encodeURIComponent(code)}`).then(showGroup).catch((e) => { $("#browse-error").textContent = e.message; });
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
  if (view === "account") loadAccount().catch((e) => { $("#profile-status").textContent = e.message; });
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
  const status = await api("/genie/status");
  $("#planner").hidden = false;
  $("#planner").textContent = status.planner === "llm" ? `AI: ${status.model}`
    : status.planner === "rules" ? "Offline rule planner (not AI)" : "AI unavailable";
  $("#chips").replaceChildren(...["Something spicy under ₹300", "Suggest something", "My usual", "Show my cart", "Track my order", "Fastest dinner?"]
    .map((text) => el("button", { type: "button", textContent: text, onclick: () => send(text) })));
  addMessage("bot", `Hi ${user.name}! Tell me what you'd like. I only order after you say yes.`);
  refreshCart();
  setInterval(refreshCart, 5000); // picks up changes made by other MCP clients
  const active = orders.find((o) => o.cancellable || o.status === "OUT_FOR_DELIVERY");
  if (active) track(active.id);
  const group = new URLSearchParams(location.search).get("group");
  if (group) { show("browse"); api(`/groups/${encodeURIComponent(group)}`).then(showGroup).catch((e) => { $("#browse-error").textContent = e.message; }); }
}

setupVoice();
setupForms().then(start).catch((error) => {
  $("#auth").hidden = false;
  $("#auth-error").textContent = error.message;
});
