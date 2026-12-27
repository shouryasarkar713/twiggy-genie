# OAuth 2.1 Design & Compatibility Assessment for Remote MCP Clients

> **Status, 2026-12-27: deferred, not implemented.** The MCP specification makes authorization optional; over HTTP, a server that supports it should follow its OAuth flow. Twiggy uses its own bearer tokens instead: they are signed, expire, name Twiggy as issuer and audience, and are checked on every request, but there is no authorization server and no protected-resource metadata (RFC 9728), so **Twiggy does not conform to that section**, and clients that offer only OAuth cannot connect (for example hosted "custom connectors"). Clients that can send a header, and any client through the stdio bridge, can: [../MCP_CLIENTS.md](../MCP_CLIENTS.md). The assignment asks for a bearer token, so nothing home-made was built in its place.

> **Status: Design Document Only — NOT Implemented.**
> This branch preserves existing PyJWT bearer authentication (`Authorization: Bearer <token>`)
> and the unauthenticated evaluation token endpoint (`POST /api/eval/token`).
> No production OAuth 2.1 flow is enabled in `feat/stages-1-4-foundation`.

## 1. Motivation & Target MCP Client Requirements

Today Twiggy's `/mcp` endpoint authenticates callers with a per-user HS256 JWT obtained from:
- `POST /api/auth/login` or `POST /api/auth/register` (end users)
- `POST /api/eval/token` (automated evaluators, controlled by `EVAL_TOKEN_ENABLED`)

Remote third-party MCP hosts (Claude web/desktop remote connectors, ChatGPT MCP connectors, Cursor remote MCP, hosted IDE agents) increasingly expect **MCP Authorization (OAuth 2.1)** rather than manually pasted long-lived bearer tokens:
- Protected Resource Metadata discovery (`/.well-known/oauth-protected-resource`, RFC 9728)
- Authorization Server Metadata (`/.well-known/oauth-authorization-server`, RFC 8414)
- OAuth 2.1 Authorization Code flow with **PKCE (S256)** mandatory (no implicit grant, no password grant)
- Resource indicator (`resource` parameter, RFC 8707) binding tokens to Twiggy's `/mcp` endpoint
- Optional Dynamic Client Registration (RFC 7591) or pre-registered client IDs / Client ID Metadata Documents depending on target host

**Assessment**: Current bearer-token authentication works for direct HTTP clients, CLI MCP clients (`claude mcp add --header`), stdio bridge (`app.mcp_stdio`), and automated evals, **but does not satisfy zero-config OAuth onboarding in third-party remote MCP hosts**.

## 2. Authorization Server vs Resource Server Responsibilities

| Role | Responsibilities | Recommended Owner |
|---|---|---|
| **Resource Server (RS)** (`twiggy /mcp` + `/api/*`) | Validate access token signature, issuer (`iss`), audience (`aud`/`resource`), expiry (`exp`), and scopes; return `401` with `WWW-Authenticate: Bearer resource_metadata="..."` on missing/invalid auth; return `403` with `insufficient_scope` when scope is lacking; resolve authenticated `user_id` strictly from validated token claims | Twiggy FastAPI app (`MCPEndpoint` + `app/services/users.py`) |
| **Authorization Server (AS)** | Authenticate user (existing email/password + consent screen showing requested scopes), enforce PKCE S256, validate exact redirect URIs, issue short-lived access tokens + rotated refresh tokens, revoke tokens, expose JWKS & AS metadata | External OIDC/OAuth 2.1 provider (e.g., Auth0/WorkOS/Keycloak/Cognito) preferred for hosted deployments; **or** a dedicated self-contained AS module only if self-hosted zero-external-dep operation is required |

Recommendation: **Keep Twiggy strictly as a Resource Server first**, delegating AS responsibilities behind standard JWKS/issuer configuration. Avoid building a homegrown OAuth 2.1 AS unless required by offline constraints.

## 3. Token Issuance, Validation & User Identity Mapping

- **Access tokens**: Short-lived JWTs (e.g., 15–60 min) signed with asymmetric keys (`RS256` or `ES256`, fetched from AS JWKS with key rotation support), strictly checking:
  - `iss` matches configured issuer
  - `aud` matches canonical Twiggy MCP resource URI (prevents token replay across services)
  - `exp`, `nbf`, `iat`, `sub` required
  - `scope` claim contains required tool scopes
- **User identity mapping**: Introduce an additive `user_identities (provider, subject, user_id)` table mapping `(iss, sub)` to Twiggy's internal `users.id` (`u_...`). No tool may ever accept `user_id` as an argument; `scope["twiggy.user_id"]` remains the single identity source.
- **Refresh tokens**: Opaque, hashed at rest, single-use **rotation with reuse detection** (reusing an old refresh token revokes the entire token family). Bound to client ID and user ID.

## 4. Scopes (Least Privilege)

| Scope | Permitted Tools / Operations |
|---|---|
| `twiggy:read` | `search_restaurants`, `get_menu`, `get_suggestions`, `view_cart`, `track_order`, `get_order_history`, `view_group_order` |
| `twiggy:cart` | `add_to_cart`, `update_cart_item`, `replace_cart_item`, `clear_cart` (and Stage 0 `apply_cart_changes`) |
| `twiggy:order` | `preview_order`, `place_order`, `cancel_order` (still strictly requires valid single-use `confirmation_id` and high-value `reconfirmation_id`!) |
| `twiggy:profile` | Read-only `/api/me` diet/allergen/city metadata for display (never loosens server-enforced restrictions) |

Note: Granting `twiggy:order` **never bypasses** backend confirmation IDs, cart version checks, dietary/allergen guards, or budget enforcement.

## 5. Redirect & Callback Handling

- Strict exact-match allowlist of redirect URIs (no wildcards, no open redirects).
- HTTPS required for non-loopback redirects; loopback (`http://127.0.0.1:<port>/callback`) permitted for native/CLI MCP clients per RFC 8252.
- Validate `state` parameter for CSRF protection on every callback.
- Require **PKCE S256** (`code_challenge_method=S256`); reject `plain` and missing challenges.
- Authorization codes single-use, short TTL (≤ 60 seconds), bound to `client_id`, `redirect_uri`, `code_challenge`, and `resource`.

## 6. Backward Compatibility

- Retain HS256 bearer-token authentication for:
  - First-party web app (`/api/auth/login`, `/api/auth/register`)
  - Evaluation endpoint (`POST /api/eval/token` when `EVAL_TOKEN_ENABLED=1`)
  - Local `app.mcp_stdio` bridge
- Feature-gate OAuth RS validation (`OAUTH_ENABLED=0` default). When enabled, dispatch on token format/issuer cleanly without allowing algorithm confusion (`alg` strictly pinned per issuer; never allow `none` or HS256 with public keys!).
- Retain `mcp==1.30.0` in this parallel track. Upgrading the MCP Python SDK major version requires a separate dedicated migration PR and compatibility test run.

## 7. Required Security Tests Before Enabling OAuth 2.1

1. Missing/invalid/expired access token returns `401` with `WWW-Authenticate` metadata link.
2. Wrong `iss`, wrong `aud`/`resource`, wrong `alg`, unsigned (`none`), and unknown `kid` rejected.
3. Insufficient scope (`twiggy:read` calling `add_to_cart` or `place_order`) returns `403`.
4. PKCE missing/mismatched `code_verifier` and `plain` method rejected.
5. Authorization code replay and redirect URI mismatch rejected.
6. Refresh token reuse revokes family.
7. Cross-user `(iss, sub)` mapping cannot access another user's cart, orders, confirmations, or conversations.
8. `place_order` with valid `twiggy:order` scope still fails without a valid single-use `confirmation_id`.
9. Rate limiting on `/oauth/token` and `/oauth/register` (if DCR enabled).
10. Zero leakage of client secrets, codes, or tokens in logs or `turn_traces`.
