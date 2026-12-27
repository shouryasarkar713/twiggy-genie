"use strict";
// The group-order page. All server and participant text is inserted with textContent, never as HTML.
const $ = (sel) => document.querySelector(sel);
const DIETS = ["nonveg", "eggetarian", "veg", "jain"];
const ALLERGENS = ["peanut", "tree_nut", "dairy", "gluten", "soy", "egg", "shellfish"];
const hostToken = sessionStorage.getItem("token");
const params = new URLSearchParams(location.search);
let groupId = params.get("id");
let guestToken = groupId && localStorage.getItem(`group:${groupId}`);
let current = null, dishes = [], rendered = "", timer = null, busy = false;

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  Object.assign(node, props);
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
}

async function api(path, { method = "GET", body } = {}) {
  const headers = {};
  if (guestToken) headers["X-Participant-Token"] = guestToken;
  else if (hostToken) headers.Authorization = `Bearer ${hostToken}`;
  if (body) headers["Content-Type"] = "application/json";
  const init = { method, headers, body: body && JSON.stringify(body) };
  // one key per change: when no reply arrives, asking once more cannot do it twice
  const keyed = method !== "GET" && /\/(items|confirm)$/.test(path);
  if (keyed) headers["Idempotency-Key"] = Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
  const send = () => fetch(`/api/group-orders${path}`, init);
  const response = await (keyed ? send().catch(send) : send());
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const issues = data.error?.details?.issues?.map((i) => `${i.field}: ${i.problem}`).join("; ");
    const error = new Error(issues || data.error?.message || `Request failed (${response.status})`);
    error.code = data.error?.code;
    error.details = data.error?.details;
    error.status = response.status;
    throw error;
  }
  return data;
}

// replaceChildren writes a null child as the text "null", so absent parts are dropped here
const fill = (node, ...children) => node.replaceChildren(...children.filter(Boolean));

const money = (value) => `₹${value}`;
const words = (s) => s.replaceAll("_", " ").toLowerCase();

function fillForm(dietSelect, box, chosenDiet, chosen) {
  dietSelect.replaceChildren(...DIETS.map((d) => el("option", { value: d, textContent: d })));
  dietSelect.value = chosenDiet;
  box.replaceChildren(...ALLERGENS.map((a) => el("label", {}, el("input", { type: "checkbox", name: "allergen", value: a, checked: chosen.includes(a) }), words(a))));
}

function showMessage(text) {
  $("#message").textContent = text;
  $("#message").hidden = false;
}

async function act(work) {
  if (busy) return;
  busy = true;
  $("#error").textContent = "";
  try {
    const result = await work();
    if (result && result.items) render(result, true);
    else await refresh(true);
  } catch (error) {
    $("#error").textContent = error.message;
    $("#error").scrollIntoView({ block: "nearest" });
    await refresh(true).catch(() => {});
  } finally {
    busy = false;
  }
}

// ---------- joining ----------
function showJoin(invite) {
  fillForm($("#join-form [name=diet]"), $("#join-allergens"), "nonveg", []);
  $("#join").hidden = false;
  $("#join-form").onsubmit = async (event) => {
    event.preventDefault();
    const data = new FormData(event.target);
    const allergens = data.getAll("allergen");
    if (data.get("other").trim()) allergens.push(data.get("other").trim());
    const limit = Number(data.get("budget_limit")) || null;
    try {
      const joined = await api("/join", { method: "POST", body: { invite, name: data.get("name"), diet: data.get("diet"), allergens, budget_limit: limit } });
      localStorage.setItem(`group:${joined.group_id}`, joined.participant_token);
      location.replace(`/group?id=${encodeURIComponent(joined.group_id)}`); // also drops the invitation from the address bar
    } catch (error) {
      $("#join-error").textContent = error.message;
    }
  };
}

// ---------- rendering ----------
function renderShare(group) {
  const invite = sessionStorage.getItem(`invite:${group.id}`);
  $("#share").hidden = !(group.is_host && group.status === "OPEN");
  $("#link").value = invite ? `${location.origin}/group#invite=${invite}` : "";
  $("#link").placeholder = "Press New link to get an invitation";
  $("#copy").disabled = $("#send-link").disabled = !invite;
  $("#send-link").hidden = !navigator.share;
}

function renderMenu(group) {
  const open = group.status === "OPEN";
  $("#menu-card").hidden = !open;
  $("#menu").replaceChildren(...dishes.map((d) => el("div", { className: "row" },
    el("span", {}, `${d.name} · ${money(d.price)} · spice ${d.spice_level}`,
      d.safe_for_you ? null : el("span", { className: "warn", textContent: ` — not for you: ${d.unsafe_reasons.join("; ")}` })),
    el("button", { type: "button", textContent: "Add", ariaLabel: `Add ${d.name}`, disabled: !group.restaurant_open || !d.safe_for_you,
      onclick: () => act(() => api(`/${group.id}/items`, { method: "POST", body: { dish_id: d.dish_id, quantity: 1 } })) }))));
}

function renderCart(group) {
  const change = (line, quantity) => act(() => api(`/${group.id}/items/${line.id}`, { method: "PUT", body: { quantity } }));
  $("#lines").replaceChildren(...group.items.map((line) => el("div", { className: "line" },
    el("div", { className: "row" },
      el("span", { textContent: `${line.quantity} × ${line.name} · ${money(line.line_total)}` }),
      el("span", { className: "qty" },
        line.can_edit ? el("button", { type: "button", textContent: "−", ariaLabel: `One less ${line.name}`, disabled: line.quantity <= 1, onclick: () => change(line, line.quantity - 1) }) : null,
        line.can_edit ? el("button", { type: "button", textContent: "+", ariaLabel: `One more ${line.name}`, onclick: () => change(line, line.quantity + 1) }) : null,
        line.can_remove ? el("button", { type: "button", textContent: "Remove", ariaLabel: `Remove ${line.name}`, onclick: () => act(() => api(`/${group.id}/items/${line.id}`, { method: "DELETE" })) }) : null)),
    el("p", { className: "muted", textContent: `Added by ${line.added_by}${line.shared_with.length ? `, shared with ${line.shared_with.join(", ")}` : ""}` }),
    line.problem ? el("p", { className: "warn", textContent: line.problem }) : null,
    line.can_share ? el("button", { type: "button", textContent: line.eating ? "Not eating this" : "I'm eating this too",
      ariaLabel: `${line.eating ? "Stop sharing" : "Share"} ${line.name} added by ${line.added_by}`,
      onclick: () => act(() => api(`/${group.id}/items/${line.id}/me`, { method: line.eating ? "DELETE" : "PUT" })) }) : null)));
  if (!group.items.length) $("#lines").replaceChildren(el("p", { className: "muted", textContent: "Nothing added yet." }));
  const q = group.quote;
  fill($("#totals"), ...(group.items.length ? [["Items", q.subtotal], ["Delivery", q.delivery_fee], ["Platform fee", q.platform_fee], ["GST", q.gst]]
    .map(([label, value]) => el("div", { className: "row muted" }, el("span", { textContent: label }), el("span", { textContent: money(value) }))) : []),
    group.items.length ? el("div", { className: "row" }, el("strong", { textContent: "Group total" }), el("strong", { textContent: money(q.total) })) : null,
    group.max_total ? el("p", { className: "muted", textContent: `Group limit ${money(group.max_total)}` }) : null,
    group.per_person_limit ? el("p", { className: "muted", textContent: `Limit per person ${money(group.per_person_limit)} (food only)` }) : null);
}

function renderPeople(group) {
  $("#people").replaceChildren(...group.members.map((m) => el("div", { className: "row" },
    el("span", { textContent: `${m.name}${m.is_host ? " (host)" : ""}${m.id === group.me.id ? " — you" : ""}` }),
    el("span", {}, money(m.subtotal), " ",
      group.is_host && !m.is_host && group.status === "OPEN"
        ? el("button", { type: "button", textContent: "Remove", ariaLabel: `Remove ${m.name} from the group`, onclick: () => {
          if (confirm(`Remove ${m.name} and their items? The invitation link will change.`)) act(async () => {
            await api(`/${group.id}/members/${m.id}`, { method: "DELETE" });
            rememberInvite((await api(`/${group.id}/invite`, { method: "POST" })).invite);
          });
        } }) : null))));
}

function renderOrder(group) {
  const order = group.order;
  $("#order").hidden = !order;
  if (!order) return;
  fill($("#order"),
    el("h2", { textContent: `Order ${order.id} · ${money(order.total)}` }),
    el("p", { className: order.status === "DELIVERED" ? "good" : "muted",
      textContent: order.minutes_remaining ? `${words(order.status)}, about ${order.minutes_remaining} min left` : words(order.status) }),
    el("ol", { className: "timeline" }, ...order.timeline.map((t) => el("li", { textContent: `${words(t.status)} · ${new Date(t.at * 1000).toLocaleTimeString()}` }))),
    group.is_host && order.cancellable ? el("button", { type: "button", textContent: "Cancel order", onclick: () => {
      if (confirm("Cancel the whole group order?")) act(() => api(`/${group.id}/cancel`, { method: "POST" }));
    } }) : null);
}

function render(group, force = false) {
  current = group;
  const fingerprint = JSON.stringify([group.version, group.status, group.order?.status, group.order?.minutes_remaining, group.restaurant_open]);
  if (!force && fingerprint === rendered) return; // do not redraw under someone's cursor
  rendered = fingerprint;
  $("#group").hidden = false;
  $("#status").hidden = false;
  $("#status").textContent = words(group.status);
  $("#title").textContent = group.restaurant_name;
  $("#subtitle").textContent = {
    OPEN: group.restaurant_open ? "Open: everyone can add dishes." : "The restaurant is closed right now, so nothing can be added.",
    CLOSED: group.is_host ? "Closed to changes. Preview the order, then confirm it." : "The host has closed the group and is checking the order.",
    PLACED: "The order has been placed.", CANCELLED: "This group order was cancelled.", EXPIRED: "This group order has expired.",
  }[group.status];
  renderShare(group);
  renderMenu(group);
  renderCart(group);
  renderPeople(group);
  renderOrder(group);
  $("#mine").hidden = group.is_host || !["OPEN", "CLOSED"].includes(group.status);
  $("#host-actions").hidden = !group.is_host || !["OPEN", "CLOSED"].includes(group.status);
  $("#close").hidden = group.status !== "OPEN";
  $("#reopen").hidden = $("#preview").hidden = group.status !== "CLOSED";
  if (group.status !== "CLOSED") $("#preview-box").replaceChildren();
}

async function refresh(force = false) {
  try {
    render(await api(`/${groupId}`), force);
  } catch (error) {
    if (error.status === 404) {
      clearInterval(timer);
      $("#group").hidden = true;
      showMessage("This group order does not exist, or you are not part of it. Ask the host for a new invitation link.");
    }
    throw error;
  }
}

function showPreview(preview, reconfirmationId) {
  const place = async () => {
    $("#error").textContent = "";
    try {
      await api(`/${groupId}/confirm`, { method: "POST", body: { confirmation_id: preview.confirmation_id, reconfirmation_id: reconfirmationId } });
      $("#preview-box").replaceChildren();
      await refresh(true);
    } catch (error) {
      if (error.code === "RECONFIRMATION_REQUIRED") return showPreview(preview, error.details.reconfirmation_id);
      $("#error").textContent = error.message;
      $("#preview-box").replaceChildren();
    }
  };
  fill($("#preview-box"),
    el("h3", { textContent: "Preview" }),
    ...preview.items.map((i) => el("div", { className: "row" }, el("span", { textContent: `${i.quantity} × ${i.name}` }), el("span", { textContent: money(i.line_total) }))),
    el("p", { className: "muted", textContent: `Items ${money(preview.subtotal)} + delivery ${money(preview.delivery_fee)} + platform fee ${money(preview.platform_fee)} + GST ${money(preview.gst)}` }),
    el("p", {}, el("strong", { textContent: `Total ${money(preview.total)}` }), ` · about ${preview.eta_minutes} min to ${preview.delivery_address}`),
    reconfirmationId ? el("p", { className: "warn", textContent: `Please confirm once more: ${preview.reconfirmation_reasons.join(" and ")}.` }) : null,
    el("button", { type: "button", className: "primary", textContent: reconfirmationId ? `Yes, really place ${money(preview.total)}` : `Place this order for ${money(preview.total)}`, onclick: place }));
}

// ---------- wiring ----------
$("#copy").onclick = async () => {
  try {
    await navigator.clipboard.writeText($("#link").value);
    $("#share-status").textContent = "Link copied.";
  } catch {
    $("#link").select();
    $("#share-status").textContent = "Copying is blocked here. The link is selected: copy it yourself.";
  }
};
$("#send-link").onclick = () => navigator.share({ title: "Join my Twiggy group order", url: $("#link").value }).catch(() => {});
const rememberInvite = (invite) => { sessionStorage.setItem(`invite:${groupId}`, invite); if (current) renderShare(current); };
$("#new-link").onclick = () => act(async () => {
  rememberInvite((await api(`/${groupId}/invite`, { method: "POST" })).invite);
  $("#share-status").textContent = "New link ready. The old one no longer works.";
});
$("#close").onclick = () => act(() => api(`/${groupId}/close`, { method: "POST" }));
$("#reopen").onclick = () => act(async () => rememberInvite((await api(`/${groupId}/reopen`, { method: "POST" })).invite));
$("#preview").onclick = () => act(async () => showPreview(await api(`/${groupId}/preview`, { method: "POST" })));
$("#cancel").onclick = () => {
  if (confirm("Cancel this group order for everyone?")) act(() => api(`/${groupId}/cancel`, { method: "POST" }));
};
$("#leave").onclick = () => {
  if (!confirm("Leave the group and remove your items?")) return;
  act(async () => {
    await api(`/${groupId}/leave`, { method: "POST" });
    localStorage.removeItem(`group:${groupId}`);
    clearInterval(timer);
    $("#group").hidden = true;
    showMessage("You left the group order.");
    return { items: null };
  });
};
$("#mine-form").onsubmit = (event) => {
  event.preventDefault();
  const data = new FormData(event.target);
  const chosen = data.getAll("allergen");
  const kept = current.me.allergens.filter((a) => !ALLERGENS.includes(a)); // allergies with no checkbox stay
  act(async () => {
    const group = await api(`/${groupId}/me`, { method: "PATCH", body: { diet: data.get("diet"), allergens: [...chosen, ...kept], budget_limit: Number(data.get("budget_limit")) || null } });
    dishes = (await api(`/${groupId}/menu`)).dishes;
    $("#mine-status").textContent = "Saved";
    return group;
  });
};

async function start() {
  const invite = new URLSearchParams(location.hash.slice(1)).get("invite");
  if (invite) return showJoin(invite);
  if (!groupId) return showMessage("Open an invitation link, or start a group order from the Restaurants tab.");
  if (!guestToken && !hostToken) return showMessage("You are not signed in to this group order. Open your invitation link again.");
  const group = await api(`/${groupId}`);
  dishes = (await api(`/${groupId}/menu`)).dishes;
  fillForm($("#mine-form [name=diet]"), $("#mine-allergens"), group.me.diet, group.me.allergens);
  $("#mine-form [name=budget_limit]").value = group.me.budget_limit || "";
  render(group, true);
  timer = setInterval(() => { if (!busy) refresh().catch(() => {}); }, 2000);
}

window.addEventListener("hashchange", () => location.reload());
start().catch((error) => showMessage(error.message));
