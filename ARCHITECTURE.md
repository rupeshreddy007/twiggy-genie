# Architecture

```
Browser ── Next.js (cookie proxy) ──▶ /api/*  ─┐
                                               ├─▶ ordering service ──▶ Postgres
Claude Desktop, Cursor, graders ─────▶ /mcp ───┤     (all the rules)
                          Genie (/api/chat) ───┘
                          is a client of /mcp
```

One FastAPI process serves the REST API, the MCP server and Genie. The web app is separate and only ever talks to the REST API.

## Where things live

| File | Job |
|---|---|
| `api/app/rules.py` | Pure safety rules: diets, allergen spellings, distance. No database, no model |
| `api/app/catalogue.py` | Search, menus, ETA |
| `api/app/ordering.py` | Cart, confirmations, orders, order status |
| `api/app/mcp_server.py` | The eight tools and bearer auth |
| `api/app/genie.py` | The agent loop, ask-or-act, and what counts as a yes |
| `api/app/llm.py` | The only file that knows the model provider |
| `api/app/routes.py`, `chat.py` | REST endpoints and the chat stream |
| `web/app/api/[...path]/route.ts` | Proxy that keeps the token in an httpOnly cookie |

## Decisions worth explaining

**The confirmation id is a database fact, not a prompt rule.** A prompt is a request that a user, a restaurant description or an over-eager model can talk its way around, and outside assistants never see our prompt at all. The id proves that this exact cart, for this user, to this address, was previewed in the last 10 minutes. `place_order` locks the row, checks the cart hash, re-runs every rule, then marks the id used in the same transaction that creates the order. Eight simultaneous calls make one order.

What the id cannot prove is that a person said yes. In Genie the app handles that: the model is never given `place_order` and never sees the id. Only the button, or a message that means nothing but yes, places the order. "Yes, but make it two" is a new request. For outside assistants, the tool is marked destructive so their client can ask.

**Ask or act is decided by code.** The model first fills in a small form about the message. Code then asks a question only if there is nothing to search on, or if "make it two" has nothing to refer to, and never twice in a row. Otherwise Genie acts, because adding to a cart is reversible.

**What the user said is applied even if the model forgets.** A stated price limit or allergy is injected into the tool calls by code. An allergy mentioned in chat sticks to the cart and can only be added to.

**Restaurant descriptions never leave the database.** Eight contain planted instructions. No tool returns a description, and no tool accepts an address.

**Order status is computed, not updated.** Placing an order stores its whole schedule, and status is worked out from the clock on every read. A sleeping or restarted server can't leave an order stuck, and no background worker is needed. Live tracking is a stream that re-reads the order each second.

**Two kinds of budget.** A limit the user states for an order is hard. The profile budget is a habit, so going over it asks twice instead of refusing. Sample intent 5 needs this: a ₹400 budget, and an order expected to reach the ₹2,000 check.

**Errors carry a `message` and a `hint`.** The message is one sentence for a person. The hint tells an assistant what to do next.

## Limits

- One API process. The per-user chat lock and the rate limits live in memory.
- Search reads one city's dishes (500 rows) and filters them in Python. That suits this dataset, not a much bigger one.
- Allergies outside the dataset's seven are matched against dish names only.
