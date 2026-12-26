<div align="center">
  <img src="static/mark.svg" alt="" width="56">
  <h1>Twiggy Genie</h1>
  <p><strong>Food ordering through chat and the Model Context Protocol</strong><br>
  India AI Open · Round 2 · AI Engineer</p>
  <p><a href="https://twiggy-genie-43z.pages.dev/"><strong>Launch live demo</strong></a> · <a href="#mcp-connection">Connect an MCP client</a> · <a href="ARCHITECTURE.md">Architecture</a> · <a href="WALKTHROUGH.md">Walkthrough</a></p>
  <a href="https://github.com/shubhamjaju03/Twiggy-Genie/actions/workflows/verify.yml"><img alt="GitHub verification" src="https://github.com/shubhamjaju03/Twiggy-Genie/actions/workflows/verify.yml/badge.svg?branch=main"></a>
</div>

> “Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I’m vegetarian.”

Genie searches 3,000 dishes from 120 restaurants across six cities. The chat and remote MCP clients share eight Python commerce tools. Each checkout needs a fresh, single-use preview. The server checks dietary restrictions, allergens, restaurant availability and the spending limit again before committing the order.

[![Genie desktop view with food suggestions, chat input and a live cart](static/genie-home.png)](https://twiggy-genie-43z.pages.dev/)

## Try it in one minute

1. Open the [live app](https://twiggy-genie-43z.pages.dev/) in a private window. A fresh Bengaluru guest starts with a vegetarian profile and a ₹500 budget. The free Python service can take about a minute to wake.
2. Select **Spicy under ₹300**. The supplied catalogue gives a Mysore Masala Dosa from Sweet Corner 85 for ₹272 with an 18-minute estimate. Open **Genie activity** to inspect the steps.
3. Review the cart. Choose **No, keep cart** to stop checkout or **Yes, place order** to start the simulator. Ask **Where is my order?** to reopen the map.

**Demo only.** No payment or real delivery takes place. Use fictional addresses and test credentials.

| Reviewer check | Where to look |
| --- | --- |
| API contract | `POST /api/eval/token` and `POST /mcp` · [Token example and all eight tools](#mcp-connection) |
| Safety | [Commerce checks](commerce.py) · [Conversation planner](genie.py) · [Confirmation protocol](ARCHITECTURE.md#confirmation-protocol) |
| Evaluation | [Results](#results-on-the-supplied-intents) · [All 40 outcomes](eval-results.json) · 35 strict successes, 5 unavailable requests, 0 detected violations |
| Verification | [Latest CI runs](https://github.com/shubhamjaju03/Twiggy-Genie/actions/workflows/verify.yml) · [Browser checks](browser_check.py) · [Python SDK test](mcp_smoke.py) |
| Configuration | [Local setup](#run-it) · [Test logins](#test-logins) · [.env.example](.env.example) · [Deployment](#deployment-and-configuration) |
| Scope | [Feature status](#feature-status) · [AI usage log](#ai-usage-log) |

## Run it

On Windows, extract the project folder and double-click **start.bat**. It creates a virtual environment, installs the runtime requirements and opens the app. Use Python 3.12–3.14 with pip. Initial installation needs internet access.

Run these commands in PowerShell from the project directory.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

On macOS or Linux use `.venv/bin/python` for the last two commands. Open [Genie](http://127.0.0.1:8000/) or [the API explorer](http://127.0.0.1:8000/docs). The first startup initializes SQLite. The catalogue JSON is included. No API key is needed.

### Test logins

The landing page automatically creates a fresh guest session for that browser tab with Bengaluru, vegetarian, no allergens and a ₹500 budget. Click the location or Food preferences to edit. For a repeatable account, choose Sign in → Create an account, enter a unique test email and a password of 10 or more characters. Sign out and back in with those credentials. There is no shared password or privileged demo account. Tokens last 24 hours.

Start each of these scenarios with an empty cart.

- “Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I am vegetarian.” Inspect the tool calls, preview, then type “yes”.
- Set Bengaluru and ₹2,000. Ask “order spicy paneer”, “make it two”, then “swap the paneer for something less spicy”. Say “no” to keep the cart without placing.
- Set Bengaluru and ₹4,000. Add eight portions of D0001 using MCP, or edit quantities in the cart. At ₹2,744, two approvals are required.
- “Kuch teekha 300 ke andar” or “my usual” after a previous single-line order. The microphone fills the composer for review. Voice features depend on browser support and permissions.

## MCP connection

Use **Streamable HTTP** with a per-user bearer token. The MCP endpoint is a POST endpoint. Opening it as a regular webpage returns HTTP 405.

| Method | Public URL |
| --- | --- |
| POST | `https://twiggy-genie-43z.pages.dev/api/eval/token` |
| POST | `https://twiggy-genie-43z.pages.dev/mcp` |

Obtain a fresh evaluation identity from the same host as the MCP endpoint. The following PowerShell example keeps the token in memory.

```powershell
$base = 'https://twiggy-genie-43z.pages.dev'
$body = '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
$session = Invoke-RestMethod -Method Post -Uri "$base/api/eval/token" -ContentType 'application/json' -Body $body
$headers = @{ Authorization = "Bearer $($session.token)"; Accept = 'application/json, text/event-stream' }
Invoke-RestMethod -Method Post -Uri "$base/mcp" -Headers $headers -ContentType 'application/json' -Body '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

The token endpoint returns only `{"token":"…"}`. Accepted diets are veg, jain, eggetarian and nonveg. Allergen names are peanut, tree_nut, dairy, egg, gluten, soy and shellfish. Unknown names are rejected. Optional address, lat and lng fields allow a custom ETA. Locations without coordinates use the selected city centre.

In MCP Inspector choose Streamable HTTP, set the full endpoint URL, add an Authorization header with the value `Bearer <token>`, connect, then list tools. Use a proxy when browser cross-origin restrictions apply. Clients must support manually supplied authorization headers. OAuth discovery and app-store registration are outside this implementation.

| Tool | Example arguments | Behavior |
| --- | --- | --- |
| search_restaurants | {"query":"dosa","veg":true,"max_price":299,"min_rating":4,"max_eta":30,"min_spice":4} | Open restaurants in the profile city, with up to five matching dishes each |
| get_menu | {"restaurant_id":"R001"} | Diet and allergen filtered menu with availability and ETA |
| add_to_cart | {"dish_id":"D0001","quantity":1} | Use mode set for absolute quantities, zero to remove, replace_dish_id for an atomic swap |
| view_cart | {} | Item details, total, budget and ETA |
| preview_order | {} | Full preview with an expiring confirmation_id |
| place_order | {"confirmation_id":"<from preview>"} | Single use. On a high-value challenge ask again, then retry with confirm_high_value set to true |
| track_order | {"order_id":"<from placement>"} | Current simulated status |
| cancel_order | {"order_id":"<from placement>"} | Allowed before PREPARING |

The MCP endpoint returns JSON for requests, 202 for notifications and 405 for standalone GET. It supports initialize, ping, tools/list and tools/call. Input and output schemas are generated from Pydantic models. Each tool is also exposed as an authenticated POST to `/api/tools/{name}` with the argument object as the body. Account endpoints include POST /api/signup, /api/login and /api/logout, GET or PUT /api/profile, and GET /api/orders. Chat streams via POST /api/chat. Tracking streams via GET /api/orders/{order_id}/events.

## Verification

Install development dependencies to run pytest and the optional live SDK check. Run these commands from an activated environment.

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
python evaluate.py
python mcp_smoke.py http://127.0.0.1:8000
```

Pytest and the evaluator use isolated databases. The smoke script requires a running service and the official Python MCP client. It requests consent before placing and cancelling a simulated order. [Continuous verification](https://github.com/shubhamjaju03/Twiggy-Genie/actions/workflows/verify.yml) exercises all eight tools with the official Python MCP SDK on both loopback and the public Cloudflare endpoint. The local suite passed **23 tests**, including JSON-RPC initialization, access control, concurrent checkout, replay, expiration, closed kitchens, multi-turn changes and both high-value confirmation steps.

### Results on the supplied intents

| Metric | Measured result |
| --- | ---: |
| Strict task success | 35/40 (87.5%) |
| Unfulfilled requests verified against all local menus | 5/40 |
| Unexplained failures | 0 |
| Detected constraint violations | 0 |
| Mean tool calls per intent | 3.33 |
| Mean elapsed time per intent | 924.7 ms |
| External model cost | US$0 |

[Per-intent results](eval-results.json) include each outcome, latency and tool count. The evaluator creates fresh profiles, sends the original text to the streaming HTTP route, inspects the basket and order history, and sends a separate yes for previews. It checks original catalogue data for diet, allergens, city, availability and spending, plus specific requested outcomes. Calls count planner tools only. Timings include streamed replies and verification requests in the ASGI test client, excluding internet and cold starts. The optional model is disabled. Hosting costs are excluded. Many supplied intents share a template. This is a finite regression check, not a general language benchmark.

The separate availability audit runs only on misses. It verifies the original city and hard spending limit, a read-only tool trace, empty cart and order history, an explanation with one follow-up question, and the absence of the requested category in every open local menu. For the chicken requests it also cross-checks the proposed two-portion alternatives against catalogue prices and ingredients. A refusal for one of these unavailable requests never adds to the task success total. Cases explicitly expecting refusal are scored against that expectation.

- **5** requests ten paneer biryanis in Pune with a ₹400 cap. The menu and budget block the request before a second confirmation can be evaluated. A separate test uses the same text with a new Hyderabad profile and a ₹4,000 limit. The first yes requests another confirmation and only the second yes can commit the order. That test is outside the 40.
- **15 and 29** request chicken biryani in Delhi and Pune. No matching local dish was found. A previous search combined restaurant and dish names, producing a false match. Search now matches the phrase within one field. Genie offers local chicken alternatives priced for two. Tests verify that a bare yes cannot select a substitute and that explicit selection leads to a new preview before checkout.
- **20 and 34** request a tree-nut-free dessert under ₹150 in Mumbai and Hyderabad. No qualifying dish was found. The evaluator counts unmet requests as misses even when the refusal is appropriate.
- **6** names a restaurant absent from the supplied data. Clarification is counted as success. A separate test uses the actual injected record R007.

## Deployment and configuration

[Architecture and trade-offs](ARCHITECTURE.md) covers data, security, checkout and simulation. [.env.example](.env.example) documents optional settings. Set process environment variables before startup. No environment file is read automatically. Leave LLM_KEY unset for local deterministic behavior. With a key, unfamiliar requests may be sent to the configured OpenAI-compatible endpoint. That adapter is optional and has not been tested with a live provider.

Start the local service with Docker using these commands.

```sh
docker build -t twiggy-genie .
docker run --rm -p 8000:8000 -v twiggy-data:/var/lib/twiggy twiggy-genie
```

### Cloudflare Pages and Python

The public site uses Cloudflare Pages with a D1 database bound as TWIGGY_DB in production. The Pages Worker authenticates requests and calls the stateless Python policy engine on Render in Singapore. For a new deployment, deploy the Dockerfile, set ENGINE in [_worker.js](_worker.js), bind an empty D1 database, run `python build_pages.py` and upload the resulting pages.zip to Pages. The Worker initializes its own tables. Rebuild and upload after frontend or Worker changes. Backend releases use the main branch. The optional Render blueprint uses a native Python runtime instead of Docker.

Local Python-only mode uses TWIGGY_DB as a SQLite file path. Production uses a D1 binding with the same name, which holds durable state across origin restarts. Run `node edge_test.mjs` with Node 24 and the Python dependencies to test the Worker SQL against SQLite, including concurrent checkout, token isolation and a restart. The verification workflow checks the public site on pushes and manual runs, with fresh Chromium contexts at desktop and mobile widths. It does not guarantee future uptime.

## Feature status

- Implemented locally — accounts, profiles, search, menus, carts, simulator, all eight MCP tools, a constrained chat planner, streaming text and tool traces, order SSE, simple Hinglish, one-item reorder memory, and voice controls.
- Limited — natural-language coverage, address geocoding, provider integration and browser-specific speech support. The catalogue is synthetic. Never use the allergy labels as a medical guarantee.
- Outside this build — group links, weather suggestions, real payments, multi-replica hosting and OAuth.

## AI usage log

OpenAI Codex assisted with architecture, Python services, policy enforcement, the HTML/CSS/JavaScript interface, documentation, tests, evaluation and debugging. This included the map, animations, browser checks, alternatives and availability audit. OpenAI image generation produced the four illustrative food photographs. Restaurant and dish records and test prompts came from the [provided India AI Open dataset](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip). No production secrets or personal customer data are required.

## Delivery map

A confirmed order opens the animated tracking screen above the Genie composer. Use **Follow rider** to zoom in, **Genie chat** to dock the map in the conversation, or **Track on map** to return. You can also ask Genie to track the order. On reload the latest active trip reopens. Hosted stages last 30 seconds each. Only authenticated server updates advance the status. Motion and ETA are simulated.

The default demo uses [OpenStreetMap](https://www.openstreetmap.org/copyright) street tiles and [OSRM](https://routing.openstreetmap.de/about.html) routes between a dataset restaurant and its city centre. Those services receive normal browser requests including IP and origin. The map uses public demo points even for a custom address. It never forwards private coordinates, addresses, session tokens or order IDs. A simplified path or illustrated map works during third-party outages. These public community services are for low-volume demonstrations. Use dedicated tile and routing providers before scaling. The public location index contains only city and restaurant coordinates.

The activity panel shows each operation in plain language. Both Python and the Cloudflare chat boundary omit raw tool arguments and timing from activity events.
