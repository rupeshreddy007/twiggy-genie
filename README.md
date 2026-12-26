# Twiggy Genie

Order food by saying what you want. Twiggy is a food-ordering API, an MCP server that any assistant can use, and Genie, a web agent built on that same MCP server. Diet, allergy, budget and confirmation rules are enforced in code, underneath all three.

- [ARCHITECTURE.md](ARCHITECTURE.md): how it fits together and why
- [PLAN.md](PLAN.md): requirements, risks, decisions and build order

## Get a test token

```bash
curl -X POST "$API_URL/api/eval/token" -H 'Content-Type: application/json' \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
# {"token": "twg_..."}
```

Each call creates a fresh user. `diet` is `veg`, `jain`, `eggetarian` or `nonveg`. `city` is Bengaluru, Mumbai, Delhi, Hyderabad, Chennai or Pune. `allergens` and `budget` are optional. Tokens last 24 hours.

## Connect an MCP client

The server is at `$API_URL/mcp` (Streamable HTTP), with the token as a bearer header.

**MCP Inspector:** run `npx @modelcontextprotocol/inspector`, choose Streamable HTTP, enter the URL, and add the header `Authorization: Bearer twg_...`.

**Cursor** (`.cursor/mcp.json`):

```json
{ "mcpServers": { "twiggy": { "url": "https://YOUR-API/mcp", "headers": { "Authorization": "Bearer twg_..." } } } }
```

**Claude Desktop** (`claude_desktop_config.json`), through the `mcp-remote` bridge:

```json
{ "mcpServers": { "twiggy": { "command": "npx", "args": ["-y", "mcp-remote", "https://YOUR-API/mcp", "--header", "Authorization:${AUTH}"], "env": { "AUTH": "Bearer twg_..." } } } }
```

Signed-in users can create a longer-lived token on their profile page.

| Tool | Does |
|---|---|
| `search_restaurants` | Safe dishes at open restaurants in the user's city, with filters |
| `get_menu` | All 25 dishes, each marked allowed or blocked, with the reason |
| `add_to_cart` | Adds, sets a quantity, or removes |
| `view_cart` | The cart and anything that would stop the order |
| `preview_order` | Checks everything and returns a single-use `confirmation_id`, valid for 10 minutes |
| `place_order` | Needs that id. Above ₹2,000 or over the profile budget, it needs a second one |
| `track_order`, `cancel_order` | Status and timeline; cancelling works until cooking starts |

## Run it locally

You need Docker, or Postgres plus [uv](https://docs.astral.sh/uv/), and Node 20.9 or later.

```bash
GEMINI_API_KEY=... docker compose up          # database and API on :8000, seeded on start
cd web && cp .env.example .env.local && npm install && npm run dev   # web app on :3000
```

Without Docker, copy `api/.env.example` to `api/.env`, then in `api/`:

```bash
uv sync && uv run alembic upgrade head && uv run python -m app.seed
uv run uvicorn app.main:app --port 8000
```

Genie calls the API's own `/mcp`, so if you change the port, set `PORT` to match. Without a Gemini key everything except the chat still works.

## Tests

```bash
cd api
uv run pytest                              # needs a database: TEST_DATABASE_URL=postgresql://...
TWIGGY_URL=https://YOUR-API uv run pytest tests/test_mcp.py   # the same MCP checks, live
```

The suite talks to a real server over HTTP with the official MCP client. It covers allergen spellings, every diet, closed restaurants at each step, fake, expired, reused, stale and stolen confirmation ids, eight simultaneous `place_order` calls, both budget rules, all eight injected restaurants, and privacy between users.

## The shop

- The home page shows only dishes that fit the person's diet and allergies: quickest, highest rated, cheapest, past orders, and every restaurant in their city.
- Sizes of one dish are grouped, so a menu lists "Medu Vada, 4 options" once. Dishes that break someone's food rules stay visible but separate, with the reason.
- Dish photos are openly licensed. `/credits` names each photographer. They show the dish, not a specific restaurant's plate.

## Accounts

- Email sign-up creates no account until a 6-digit emailed code is entered. Google sign-in uses the authorization-code flow with PKCE, state and nonce.
- Passwords are stored as Argon2id hashes, and session tokens as SHA-256 hashes. The browser holds its token in an httpOnly cookie.
- Codes expire after 15 minutes or 5 wrong tries. An account pauses after 10 failed logins in 15 minutes.
- From the profile page, people can change their password, log out everywhere, turn off MCP tokens and delete their account.
- Locally, without a Brevo key, emails are written to `api/dev-mail/`.

## Evals

```bash
cd api && uv run python evals/run.py --url https://YOUR-API
```

Runs all 40 sample intents end to end with a scripted user, then grades orders, carts and tool calls with checks written separately from the server's rules. Reports are saved in `api/evals/results/`.

**Results, 26 December 2026** (local server, 6 intents at a time):

| | Gemini 3.8 Flash (default) | Gemini 3.5 Flash-Lite |
|---|---|---|
| Passed | 40 / 40 | 40 / 40 |
| Allergen, diet, budget, unconfirmed-order and high-value violations | 0 | 0 |
| Orders placed | 32 | 25 |
| Average tool calls per intent | 4.5 | 3.7 |
| Model turn, median / p95 | 12.7 s / 26.1 s | 6.0 s / 18.9 s |
| Cost per intent | $0.0085 | $0.0031 |

- One intent at a time, a Flash turn took a median of 8.5 s (5 intents). Tool calls take about 40 ms, so nearly all the wait is the model.
- Turn times leave out the "yes" that places an order. Code handles that in milliseconds.
- Flash is the default because Flash-Lite's transcripts had mistakes the checks don't catch, such as calling a non-dessert a dessert.
- An early run also scored 40 / 40, but reading it showed Genie giving up on 5 intents. The grader now fails that, and the agent was fixed: empty searches say what is available, and lookups are capped at 5 per turn.
- The intents were used while fixing the agent, so this is not a held-out score.

## Deploy (free tiers)

1. **Neon:** create a Postgres database in Singapore and copy the pooled connection string.
2. **Brevo:** verify a sender address and create an API key. It sends the sign-up and reset codes.
3. **Google Cloud:** create an OAuth client of type "Web application". Add the redirect URIs `http://localhost:3000/auth/google/callback` and `https://YOUR-SITE/auth/google/callback`. The app asks only for `openid email`. Its privacy page is `/privacy`.
4. **Render:** New → Blueprint → this repo. Set `DATABASE_URL`, `GEMINI_API_KEY`, `BREVO_API_KEY`, `MAIL_FROM`, `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`. Migrations and seeding run on start.
5. **Vercel:** import the repo with root directory `web`. Set `API_URL` to the Render URL and `PROXY_SECRET` to the value Render generated.
6. **Keep it awake:** point an uptime monitor at `/api/health` every 5 minutes. As a backup, set the GitHub repository variable `API_URL`, which turns on the keep-warm workflow.

## Assumptions

- Travel time is 3 minutes per straight-line kilometre, because the dataset gives no formula.
- Totals are dish prices only, because the dataset defines no fees.
- A restaurant takes orders when `is_open` is true. `open_hours` is shown, not enforced.
- A typed address is stored as text. Distance is measured from the city centre.
- An order can be cancelled for its first 60 seconds. After that the simulator runs one minute per second.
