# AI connections

Three different things can put a model in front of Twiggy. All of them act through the same tool layer, so the cart,
allergy, budget, preview and confirmation rules are the application's, whichever model is used.

| Kind | Who pays, how it signs in | Where the credential lives |
|---|---|---|
| **Claude CLI on your computer** | your own Claude subscription, `claude auth login` | with Claude Code; Twiggy never sees it |
| **Your own API key** | your API account with that provider | in Twiggy's database, encrypted |
| **External assistant (MCP)** | the assistant's own sign-in | with the assistant; see [MCP_CLIENTS.md](MCP_CLIENTS.md) |

A choice made under **Account → AI connection** applies to that account only and takes precedence over the server's
`LLM_PROVIDER`. If the chosen model cannot be used, chat says so and nothing else answers in its place.

## Claude Haiku through your own Claude Code CLI

This is for running Twiggy on your own computer for yourself.

1. Install [Claude Code](https://code.claude.com/docs), then run `claude auth login` and sign in with your subscription.
2. In `.env`: `TWIGGY_LOCAL_CLAUDE=1`. With no `LLM_PROVIDER` set, Haiku is then the default for chat.
3. Start Twiggy on your computer and open `http://localhost:8000`.
4. Account → AI connection → **Use this**, then **Test connection**. It shows the model that actually answered.

What it does: each chat turn starts one `claude -p` process in an empty temporary folder, with built-in tools,
settings, memory and other MCP servers switched off, and no session saved. API-key variables are removed from its
environment, so it can only use your login. Twiggy checks that the CLI reports your subscription and the exact model
requested, and fails the turn if either differs. At most two run at once.

What it refuses: it is off unless `TWIGGY_LOCAL_CLAUDE=1`; off on Render or with `TWIGGY_ENV=production`; answers
only requests from the same computer (loopback address, a `localhost` Host and Origin, no forwarding headers); and
can be connected by one Twiggy account only; other accounts cannot use it, whatever `LLM_PROVIDER` says. A proxy
or tunnel that adds no forwarding header cannot be detected, so never put one in front of a copy with this turned on.

**Terms.** Anthropic's [Claude Code legal page](https://code.claude.com/docs/en/legal-and-compliance) says third-party
developers may not offer claude.ai login or route users' subscription credentials through their products, and also
that an end user may sign in to the unmodified Claude Code binary with their own subscription. Running your own copy
with your own login is ordinary use. **Whether other people may be given this feature is not settled by those
texts**: do not offer it as a product feature without written agreement from Anthropic. For anyone else, use an API
key. This project never extracts, copies or stores Claude tokens.

## Your own API key

Account → AI connection → Your own API key: NVIDIA NIM, OpenAI, Anthropic, Google Gemini, Groq or OpenRouter.
Keys are sealed with AES-256-GCM and bound to your account. The sealing key is `TWIGGY_SECRETS_KEY` (32 bytes, base64);
on your own computer, without it, a key file is created beside the database. A hosted server without
`TWIGGY_SECRETS_KEY` stores no keys. A key is never sent back to the browser; only its last four characters are shown.
Keys go only to that provider's own address. Saving again replaces the key; Disconnect deletes it.

Only NVIDIA and the Claude CLI have been run against live models in this project. The other providers share the
tested adapters and were checked with stand-ins, not with real accounts.

## Not offered

- **Sign in with ChatGPT / Codex.** OpenAI offers it for open-source and locally run personal projects; hosted and
  paid apps must apply. This repository has no licence yet, so it does not qualify as open source, and nothing is
  implemented. Use Codex as an MCP client instead.
- **Antigravity or Gemini CLI as the runtime.** Not implemented. Use them as MCP clients. Never reuse their login.
