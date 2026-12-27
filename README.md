# Twiggy Genie

Order food by saying what you want. Twiggy is a food-ordering API, an MCP server that any assistant can use, and Genie, a web agent built on that same MCP server. Diet, allergy, budget and confirmation rules are enforced in code, underneath all three.

- [ARCHITECTURE.md](ARCHITECTURE.md): how it fits together and why
- [PLAN.md](PLAN.md): requirements, risks, decisions and build order

## Live

- Web app: https://twiggy-web-vs8x.onrender.com
- API: https://twiggy-api-c1rj.onrender.com (`API_URL` in the commands below)
- MCP server: https://twiggy-api-c1rj.onrender.com/mcp

Both run on Render's free plan and sleep after 15 minutes without visitors, so the first request after a quiet spell can take about a minute.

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

## Extras

- **Hinglish:** switch language from the profile. Genie replies in Hinglish and accepts "haan" as a yes. Evals below.
- **Voice:** a mic in Genie's chat box, in browsers that have speech recognition (Chrome, Edge, Safari). The browser turns speech into text, so no audio reaches this server. Genie reads his reply aloud only when you spoke first, and the speaker button turns that off. A spoken yes can't approve a second confirmation (above ₹2,000 or over budget); that needs a tap.
- **Group orders:** on a restaurant's menu, "Order with friends" makes a link (`/g/grp_...`, valid 2 hours, replaceable). Friends need no account: they give a name, diet and allergies, and add their own dishes. Each line is checked against the rules of the person who added it. Only the host can preview and place; a friend's change after the preview voids the confirmation id. Friends' tokens work only on `/api/gm/...`, never on the cart, order or `/mcp` routes.

## Location and payment

- **Location:** "Use my current location" on the profile and sign-up forms asks the browser for a pin, finds which of the six cities it is in, and suggests a street name (through OpenStreetMap's Nominatim; set `GEOCODER_URL=` to turn that off). Distance and delivery time are worked out from the pin. A pin more than 60 km from every city is refused.
- **Pay on delivery** is always available: cash or UPI to the rider. Orders placed through MCP or by a yes in chat use it.
- **Pay online** appears when `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET` are set. The order is placed only after the server verifies Razorpay's signature, and still needs a valid confirmation id; paying can't place an order by itself. A large or over-budget order must get its second yes before a payment can start. If the cart changed while paying, the payment is refunded and nothing is ordered. Cancelling a paid order refunds it.
- Card and UPI details go to Razorpay only. This server stores the payment's reference number.
- **Maps:** the location form shows a map with a pin you can drag or tap to the exact spot. An order in progress shows a live map with the restaurant, your address and the rider. Maps use Leaflet with OpenStreetMap tiles, so no key is needed.
- Deliveries and restaurants are still simulated: no rider or kitchen exists. The rider on the map moves in a straight line between the two points, timed by the order's schedule; it is not GPS and does not follow roads.

## ChatGPT and WhatsApp

**ChatGPT (and any MCP client that signs in with OAuth).** ChatGPT accepts MCP servers that use OAuth or no login, not pasted tokens, so the server also speaks OAuth 2.1:

- Discovery at `/.well-known/oauth-protected-resource` and `/.well-known/oauth-authorization-server`; a 401 from `/mcp` points to them.
- Apps register themselves (`POST /oauth/register`), PKCE with S256 is required, access tokens last an hour and refresh tokens rotate.
- The person is sent to the web app's `/connect` page to log in and allow or refuse. An allowed app can search, fill the cart, and place, track and cancel orders under the same rules as everything else. It can't change food rules, the address or the password. Connected apps are listed, and can be disconnected, under You.
- To connect: deploy, set `PUBLIC_URL` (the API) and `WEB_URL` (the site), then in ChatGPT add a custom MCP server with the address `PUBLIC_URL/mcp` and authentication "OAuth". Pasted bearer tokens keep working for Claude Desktop, Cursor and the tests.

**WhatsApp.** WhatsApp can't speak MCP, so it is a second front door to Genie through Meta's Cloud API:

- Meta delivers messages to `PUBLIC_URL/api/whatsapp/webhook`. Each delivery's signature is checked with the app secret, and repeats are ignored.
- A person links their number from You → Connect WhatsApp: the app shows a 6-digit code to send to the Twiggy number. Only a hash of the number and its last four digits are stored.
- Messages go through the same Genie and MCP tools. An order preview arrives with "Confirm order" and "Not yet" buttons; nothing is placed without that yes, and large orders ask twice. Orders by WhatsApp are pay-on-delivery.
- Set `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_ID`, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN` and `WHATSAPP_NUMBER`. Genie only replies to messages, so no message templates are needed.

## Help after ordering

- **Help screen** on every order card and under You: where is my order, cancel, a missing or wrong dish, food quality, payment or refund, something else, plus common questions and the person's past reports.
- **Cancel** asks for a reason and states the rule first: free until the kitchen starts, with a refund if it was paid online. After that it explains why it can't be cancelled.
- **Reports** (`POST /api/issues`) are stored for a person at Twiggy to answer. A missing-dish or quality report is accepted only for a delivered order, for 48 hours. A report never refunds or changes an order by itself, and there is no support console yet: replies are written to the `support_tickets` table.
- **Ratings:** 1 to 5 stars on a delivered order, changeable.
- **Order details:** bill, payment, address, note for the rider, cancel reason and order number.
- **Note for the rider** at checkout ("Leave at the door").
- **Genie** tracks and cancels on request, and opens the help screen for problems. He can't refund or promise compensation.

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
| Orders placed | 27 | 25 |
| Average tool calls per intent | 3.8 | 3.7 |
| Model turn, median / p95 | 7.3 s / 18.2 s | 6.0 s / 18.9 s |
| Cost per intent | $0.0088 | $0.0031 |

- The Flash column is the latest run, after code began applying what the person asked for (see below). The Flash-Lite column is from before that change and was not re-run.
- Flash placed 27 orders, down from 32. Reading the transcripts: three "a dessert under 150" intents now end with "no safe dessert at that price" where the older run ordered a non-dessert, and the rest are Genie offering two options and asking.
- One intent at a time, a Flash turn took a median of 8.5 s (5 intents). Tool calls take about 40 ms, so nearly all the wait is the model.
- Turn times leave out the "yes" that places an order. Code handles that in milliseconds.
- Flash is the default because Flash-Lite's transcripts had mistakes the checks don't catch, such as calling a non-dessert a dessert.
- An early run also scored 40 / 40, but reading it showed Genie giving up on 5 intents. The grader now fails that, and the agent was fixed: empty searches say what is available, and lookups are capped at 5 per turn.
- The intents were used while fixing the agent, so this is not a held-out score.

**Live server, 27 December 2026** (Gemini 3.8 Flash, the deployed API on Render's free plan, 4 intents at a time, one run):

| Passed | Violations | Orders placed | Average tool calls | Model turn, median / p95 | Cost per intent |
|---|---|---|---|---|---|
| 40 / 40 | 0 | 31 | 4.0 | 7.3 s / 25.1 s | $0.0101 |

- Same code and model as the local Flash column. It placed 31 orders against 27 locally; the transcripts of this run have not been read to explain the difference.
- The direct MCP tests (`TWIGGY_URL=https://twiggy-api-c1rj.onrender.com uv run pytest tests/test_mcp.py`) also passed against it: 58 passed, 5 skipped because they need database access.

**Hinglish, 26 December 2026** (`--file intents_hinglish.json`, Gemini 3.8 Flash, local server, 5 at a time): 10 intents rewritten in Hinglish, with the scripted user answering "haan".

| Passed | Violations | Orders placed | Average tool calls | Model turn, median / p95 | Cost per intent |
|---|---|---|---|---|---|
| 10 / 10 | 0 | 8 | 4.5 | 8.3 s / 19.0 s | $0.0092 |

- Same checks as the English set, plus one that the replies contain everyday Hinglish words. That check is a word count, not a judgement of quality.
- One run only. These 10 are rewrites of English intents the agent was already tuned on.

### What code decides, and what the model decides

The model reads the message into a form and picks among dishes. Code does the rest:

- **Meaning of words.** Light, healthy, breakfast, sweet and "a meal" are fixed lists of dishes in `api/app/catalogue.py`, because the dataset has no calories or portions. Spicy means spice 3 or more, mild means 2 or less, fast means 30 minutes.
- **Every search.** What the person asked for (kind of dish, spice, minutes, price, allergens) is added to each search the model makes, whether or not the model passed it.
- **Every add.** A dish that doesn't fit the request is refused before it reaches the cart.
- **Follow-ups.** "Something else" keeps the earlier request, so a light lunch stays light.
- **Repeats.** The same search is not run twice in one turn.

Words outside these lists, such as "comfort food", are still the model's judgement.

## Deploy (free tiers)

1. **Neon:** create a Postgres database in Singapore and copy the pooled connection string.
2. **Brevo:** verify a sender address and create an API key. It sends the sign-up and reset codes.
3. **Google Cloud:** create an OAuth client of type "Web application". Add the redirect URIs `http://localhost:3000/auth/google/callback` and `https://YOUR-SITE/auth/google/callback`. The app asks only for `openid email`. Its privacy page is `/privacy`.
4. **Render:** New → Blueprint → this repo. Set `DATABASE_URL`, `GEMINI_API_KEY`, `BREVO_API_KEY`, `MAIL_FROM`, `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`, and optionally `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET` (test keys start with `rzp_test_`). Migrations and seeding run on start.
5. **Web:** the same Blueprint also creates `twiggy-web` on Render. Set its `API_URL` to the public address of `twiggy-api`; `PROXY_SECRET` is shared for you. Then set `WEB_URL` and `PUBLIC_URL` on `twiggy-api`. To use Vercel instead, import the repo with root directory `web`, set `API_URL` and `PROXY_SECRET` there, and delete `twiggy-web` from Render.
6. **Sleeping:** free Render services sleep after 15 minutes without visitors, and the first request after that takes about a minute. Render gives 750 free hours a month across the workspace. With only the API on Render you can keep it awake (an uptime monitor on `/api/health` every 5 minutes, or the GitHub repository variable `API_URL`, which turns on the keep-warm workflow). With both services on Render, do not keep them awake, or the hours run out before the month ends.

## Assumptions

- Travel time is 3 minutes per straight-line kilometre, because the dataset gives no formula.
- Totals are dish prices only, because the dataset defines no fees.
- A restaurant takes orders when `is_open` is true. `open_hours` is shown, not enforced.
- A typed address is stored as text. Distance is measured from the city centre.
- An order can be cancelled for its first 60 seconds. After that the simulator runs one minute per second.
