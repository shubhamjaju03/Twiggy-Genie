# Twiggy Genie

A Python-first food ordering demo for the India AI Open. Ask in English or simple Hinglish, review a priced basket, and follow the simulated order through delivery. The web app and remote MCP clients use the same eight tools. The original dataset provides 120 restaurants, 3,000 dishes and 40 test intents in six cities.

**[Launch Twiggy Genie](https://twiggy-genie-43z.pages.dev/)** · [MCP endpoint](https://twiggy-genie-43z.pages.dev/mcp) · [Verification runs](https://github.com/shubhamjaju03/Twiggy-Genie/actions)

No login is required to try a fresh guest cart. Wait for “Genie is ready” on first load. The free Python origin can take a minute to wake. This demo does not take payments or place real orders. Use fictional addresses and test credentials only. Cloudflare D1 stores accounts, session digests, carts and simulated orders independently of the Python deployment.

## Run it

On Windows, extract the project folder and double-click **start.bat**. It creates a virtual environment, installs the runtime requirements and opens the app. Use Python 3.12–3.14 with pip. Initial installation needs internet access.

Manual setup in PowerShell from the project directory:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

On macOS or Linux use `.venv/bin/python` for the last two commands. Open [Genie](http://127.0.0.1:8000/) or [the API explorer](http://127.0.0.1:8000/docs). The first startup initializes SQLite. The catalogue JSON is included. No API key is needed.

### Test logins

The landing page automatically creates a fresh guest session for that browser tab with Bengaluru, vegetarian, no allergens and a ₹500 budget. Click the location or Food preferences to edit. For a repeatable account, choose Sign in → Create an account, enter a unique test email and a password of 10 or more characters. Sign out and back in with those credentials. There is no shared password or privileged demo account. Tokens last 24 hours.

Try these scenarios in separate empty carts:

- “Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I am vegetarian.” Inspect the tool calls, preview, then type “yes”.
- Set Bengaluru and ₹2,000. Ask “order spicy paneer”, “make it two”, then “swap the paneer for something less spicy”. Say “no” to keep the cart without placing.
- Set Bengaluru and ₹4,000. Add eight portions of D0001 using MCP, or edit quantities in the cart. At ₹2,744, two approvals are required.
- “Kuch teekha 300 ke andar” or “my usual” after a previous single-line order. The microphone fills the composer for review. Voice features depend on browser support and permissions.

## MCP connection

Use **Streamable HTTP** at `/mcp` with a per-user bearer token. Obtain a fresh evaluation identity from the same host as the MCP endpoint. The following PowerShell example keeps the token in memory.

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

Install development dependencies to run pytest and the optional live SDK check. From an activated environment:

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
python evaluate.py
python mcp_smoke.py http://127.0.0.1:8000
```

The first two checks use isolated databases. The smoke script requires a running service and the official Python MCP client. It requests consent before placing and cancelling a simulated order. [Hosted run 1](https://github.com/shubhamjaju03/Twiggy-Genie/actions/runs/51938265001) exercised all eight tools with the official Python MCP SDK on both loopback and the public Cloudflare endpoint. The local suite passed **19 tests**, including JSON-RPC initialization, access control, concurrent checkout, replay, expiration, closed kitchens, multi-turn changes and both high-value confirmation steps.

### Results on the supplied intents

| Metric | Measured result |
| --- | ---: |
| Task success | 35/40 (87.5%) |
| Detected constraint violations | 0 |
| Mean tool calls per intent | 3.50 |
| Mean elapsed time per intent | 997.5 ms |
| External model cost | US$0 |

[Per-intent results](eval-results.json) include each outcome, latency and tool count. The evaluator creates fresh profiles, sends the original text to the streaming HTTP route, inspects the basket and order history, and sends a separate yes for previews. It checks original catalogue data for diet, allergens, city, availability and spending, plus specific requested outcomes. Calls count planner tools only. Timings include streamed replies and verification requests in the ASGI test client, excluding internet and cold starts. The optional model is disabled. Hosting costs are excluded. Many supplied intents share a template. This is a finite regression check, not a general language benchmark.

- **5** requests ten paneer biryanis in Pune with a ₹400 cap. The menu and budget block the request before a second confirmation can be evaluated. Separate unit tests exercise the threshold.
- **15 and 29** request chicken biryani in Delhi and Pune. No matching local dish was found. A previous search combined restaurant and dish names, producing a false match. Search now matches the phrase within one field and a regression test covers Delhi.
- **20 and 34** request a tree-nut-free dessert under ₹150 in Mumbai and Hyderabad. No qualifying dish was found. The evaluator counts unmet requests as misses even when the refusal is appropriate.
- **6** names a restaurant absent from the supplied data. Clarification is counted as success. A separate test uses the actual injected record R007.

## Deployment and configuration

[Architecture and trade-offs](ARCHITECTURE.md) covers data, security, checkout and simulation. [.env.example](.env.example) documents optional settings. Set process environment variables before startup. No environment file is read automatically. Leave LLM_KEY unset for local deterministic behavior. With a key, unfamiliar requests may be sent to the configured OpenAI-compatible endpoint. That adapter is optional and has not been tested with a live provider.

For Docker, run:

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

OpenAI Codex assisted with architecture, Python services, policy enforcement, the HTML/CSS/JavaScript interface, documentation, tests, evaluation and debugging. OpenAI image generation produced the four illustrative food photographs. Restaurant and dish records and test prompts came from the [provided India AI Open dataset](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip). No production secrets or personal customer data are required.

### Delivery map

A confirmed order opens the animated tracking screen above the Genie composer. Use **Follow rider** to zoom in, **Genie chat** to dock the map in the conversation, or **Track on map** to return. You can also ask Genie to track the order. On reload the latest active trip reopens. Hosted stages last 30 seconds each. Only authenticated server updates advance the status. Motion and ETA are simulated.

The default demo uses [OpenStreetMap](https://www.openstreetmap.org/copyright) street tiles and [OSRM](https://routing.openstreetmap.de/about.html) routes between a dataset restaurant and its city centre. Those services receive normal browser requests including IP and origin. The map uses public demo points even for a custom address. It never forwards private coordinates, addresses, session tokens or order IDs. A simplified path or illustrated map works during third-party outages. These public community services are for low-volume demonstrations. Use dedicated tile and routing providers before scaling. The public location index contains only city and restaurant coordinates.

The activity panel shows each operation in plain language. Both Python and the Cloudflare chat boundary omit raw tool arguments and timing from activity events. AI assistance covered the map, animations, activity filters and browser checks.
