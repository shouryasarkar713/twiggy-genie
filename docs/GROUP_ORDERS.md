# Group orders

A host picks a restaurant and shares a link. Friends join without a Twiggy account, add dishes, and the host places one order.

## Flow

1. Restaurants tab, **Start group order**. The page `/group?id=…` opens with an invitation link `/group#invite=…`.
2. A friend opens the link, enters a name, and optionally their diet, allergies and spending limit.
3. Everyone adds dishes. To share someone's dish, tap **I'm eating this too** on it. The page updates every 2 seconds.
4. Host: **Close to changes**, **Preview order**, then **Place this order**. Above ₹2,000 or the host's budget a second confirmation is asked.
5. Everyone in the group sees the order status.

States: `OPEN → CLOSED → PLACED`, with `CLOSED → OPEN` (reopen), and `OPEN/CLOSED → CANCELLED or EXPIRED`. Transitions are checked on the server. Groups expire after `GROUP_TTL_SECONDS` (4 hours).

## Who can do what

| Action | Guest | Host |
|---|---|---|
| Read the group, its menu and order status | own group | own group |
| Add dishes; change their quantity | own lines | own lines |
| Remove a line | own | any |
| Join or leave as an eater of someone's dish | yourself only | yourself only |
| Change diet, allergies, limit (only stricter once the group is closed) | own | allergies and diet come from the account |
| Leave (also while closed) | yes | no (cancel instead) |
| Remove a member (which also cancels the invitation link), new link, close, reopen, preview, confirm, cancel | no | yes |

## Credentials

- **Invitation:** 256 random bits, stored as SHA-256, carried in the URL fragment (not sent to the server in a request line, so not logged). Only usable while the group is open. Replaced on demand; cleared on close, cancel and expiry.
- **Removed members** cannot come back with the old link, because removing them revokes it. The page then makes a new one.
- **Names** are letters of one alphabet, digits and simple punctuation: no invisible characters, brackets, colons or mixed alphabets, so one name cannot pose as another.
- **Participant token:** 256 random bits, stored as SHA-256, sent in `X-Participant-Token`, valid for one group, removed when the member leaves. The page keeps it in `localStorage` so a reload works.
- **Host:** the normal account token. A request carrying a participant token never has host rights.

Anyone holding an open invitation can join under any free name. Share it only with the people you mean, and check the People list before confirming.

## Restrictions and money

- Every dish is checked against **everyone who will eat it**, when added or increased, and again at preview and confirmation. A guest sees their own reasons; others only see that the dish does not suit a named person.
- Personal limits (the host's per-person limit and the guest's own, whichever is lower) apply to **food subtotals**; a shared dish is split evenly, rounded up.
- The group limit applies to the **whole bill** including fees and GST.
- All prices and totals come from the database.
- Menu allergen data says nothing about cross-contamination.

## Consistency

Every change runs in one `BEGIN IMMEDIATE` transaction and raises the group version. A preview is bound to that version and a hash of lines, prices, total and the host profile. Repeating a successful confirmation returns the same order. A group confirmation id cannot place a personal cart, or the reverse.

## API (`/api/group-orders`)

| Method and path | Who |
|---|---|
| `POST /` `{restaurant_id, max_total?, per_person_limit?}`, `GET /` | account |
| `POST /join` `{invite, name, diet?, allergens?, budget_limit?}` | anyone with the link |
| `GET /{id}`, `GET /{id}/menu`, `PATCH /{id}/me`, `POST /{id}/leave` | member |
| `POST /{id}/items`, `PUT` and `DELETE /{id}/items/{line}`, `PUT` and `DELETE /{id}/items/{line}/me` | member |
| `POST /{id}/invite`, `/close`, `/reopen`, `/preview`, `/confirm`, `/cancel`; `DELETE /{id}/members/{member}`; `GET /{id}/attribution/{order}` | host |

MCP: `view_group_order` (read only, host).

The older code-based endpoints under `/api/groups` are retired: they answer `410 Gone`, because anyone who learned a
code could read members' names and add dishes. Their tables are left in the database, untouched.

## Changes and limits

Sending the same diet, allergies or limit again changes nothing, so it does not invalidate the host's preview. Anyone
may stop sharing a dish at any time; if that leaves someone over their limit, preview and checkout refuse and name them
until the order is changed. Names may not contain commas.

## How long a guest keeps access

| When | A guest's token |
|---|---|
| group open or closed | works; changes follow the group's state |
| expired or cancelled, up to 24 hours after the group's expiry time | read only (`GET /{id}`, `GET /{id}/menu`) |
| placed, up to 24 hours after the order was placed | read only, including order status |
| after that | revoked (404); the guest's diet, allergies and limit are erased |

The period is `GROUP_RETENTION_SECONDS` (default 86400). It is applied on every group request and by a background
loop, so it holds after a restart. The host keeps the group, the order and "who ordered what"; guests' names stay in
that record.
