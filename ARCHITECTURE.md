# Inside Twiggy Genie

A restaurant can describe food. Only an authenticated caller can request an action, and only the commerce layer can commit it. All money is integer INR. No payment, delivery partner or external food service is involved.

## Request path

Cloudflare Pages serves the public web assets. Its Worker rejects foreign browser origins, authenticates bearer tokens against Cloudflare D1 and disables dynamic caching. The stateless Python engine in Singapore receives only the state needed for that operation. It never receives the production bearer token or D1 credentials. Local and hosted modes share the same policy code.

### Hosted request flow

```mermaid
flowchart TD
  Web["Genie web chat"] -->|Chat, cart and tracking| Edge["Cloudflare Pages Worker"]
  External["MCP client"] -->|Bearer POST /mcp| Edge
  Edge -->|Read session and account| DB[("Cloudflare D1")]
  Edge -->|One account snapshot| Python["FastAPI on Render"]
  Python --> Planner["Genie planner"]
  Planner --> Tools["MCP dispatcher"]
  Python --> Tools
  Tools --> Commerce["Commerce policies"]
  Commerce --> Catalog["Restaurant and dish JSON"]
  Commerce --> Result["Validated result and proposed updates"]
  Result --> Edge
  Edge -->|Atomic write with revision check| DB
  Edge -->|Chat and order events| Web
```

### Production persistence

1. The Worker owns accounts, sessions, orders and rate limits. D1 stores only session digests. Signup and login use the Python scrypt functions over HTTPS. A verifier is never returned to the browser.
2. For each operation, the Worker loads one account with its random revision and, when needed, the latest and explicitly requested owner-scoped orders. The Python engine projects this data into an isolated in-memory SQLite connection and runs the same tools as local mode. Its public compute endpoint cannot read D1 or persist changes.
3. The Worker commits the resulting account state only when the stored revision still matches and the session remains valid. Each associated order write checks the same winning revision within one atomic D1 batch. Concurrent requests cannot both consume the same preview. Conflicts return HTTP 409.
4. The Worker streams tool records and reply fragments after committing. Live tracking reads D1 every four seconds until delivery or cancellation. Both runtimes use 30-second stages in production. The public site relies on the Python origin for business operations and may experience cold starts. Current quotas and the lack of an uptime SLA make this a simulated deployment.

### Local execution

```mermaid
flowchart TD
  Browser["Genie web app"] -->|Bearer + chat| Chat["FastAPI chat and SSE"]
  Chat --> Plan["Conversation planner"]
  Plan -->|Optional search hints| Model["Tool-calling model"]
  Plan -->|In-process JSON-RPC| MCP["MCP dispatcher"]
  Client["External MCP client"] -->|POST /mcp| Auth["Session lookup"]
  Auth --> MCP
  Browser -->|Cart edits| Rest["Commerce HTTP API"]
  MCP --> Policy["Typed commerce operations"]
  Rest --> Policy
  Policy --> Menu["Read-only catalogue"]
  Policy --> DB[("SQLite WAL")]
  DB --> Status["Elapsed-time simulator"]
  Status -->|Order SSE| Browser
```

The local server is one Python process. Genie uses the same JSON-RPC dispatcher, validation, output models and operation functions as a remote tool client. In-process calls avoid network loopback. The optional model proposes a search for an otherwise unresolved phrase. The planner retains control of mutations. The model receives the user's message alone and no credentials, records or restaurant descriptions.

## Data model

In production, D1 stores an account UUID, optional login verifier, JSON state, random revision and creation time in `accounts`. Sessions and orders reference the account UUID. The order key is `(uid, id)`. The `limits` table counts requests in short-lived buckets. The local database and the per-request working copy use the following schema.

| Entity | Identity and contents |
| --- | --- |
| users | Integer primary key, optional unique email and salted scrypt password hash, JSON profile, cart, active preview and chat state |
| sessions | SHA-256 digest of a random bearer token, user foreign key and absolute expiry |
| orders | Random order ID, user foreign key, immutable snapshot of priced items and destination, placement timestamp, cancellation flag |
| restaurants | Read-only index by original R ID. Description discarded at import |
| dishes | Read-only index by original D ID and grouped by restaurant ID |

Cart quantities are keyed by dish ID. Prices and ownership never come from request arguments. Each operation reloads the profile, and all order lookups include the session user. A profile edit clears the cart, preview and conversational state. One basket belongs to one kitchen. This keeps ETA, totals and the cancellation window unambiguous.

## Confirmation protocol

1. A cart edit builds a candidate cart, validates every line and commits it with the previous preview removed. If validation fails the old cart survives.
2. Preview recomputes amounts, creates a random 192-bit confirmation ID and stores it for 300 seconds on that user. The next preview supersedes it. The chat client gets a summary without the ID.
3. Only a separate affirmative turn reaches placement in Genie. An unrelated turn drops the pending chat approval. An external client must display the preview and collect human consent. The server cannot observe what a third-party assistant actually showed its user.
4. Placement opens a SQLite write transaction, checks the owner, ID, deadline and recalculated cart, then inserts an order and clears the preview and basket. A concurrent replay sees no usable ID.
5. For totals above ₹2,000, even a first request containing the high-value flag only records a challenge. A subsequent request must carry the same ID and an explicit high-value approval. The hard profile budget takes precedence.

## How the planner chooses

A specific dish, cuisine or constraint can start a search. Vague requests, missing context, conflicting options and unidentified restaurants produce a question. Search results are ranked by dish rating, ETA and price. The planner divides the remaining budget by quantity before searching. A request for options returns selectable dishes. A direct meal request builds a preview. A substitute is never silently ordered. Quantity changes and single-item swaps require a fresh preview. A failed swap leaves the previous basket intact. If the exact dish is unavailable, Genie may offer alternatives with the same main ingredient, quantity, city, spending limit and dietary filters. A bare yes cannot select an alternative. Selecting an option creates a new preview.

Diet, allergens, city, availability, budget and approval are enforced independently of any model. Vegetarian excludes egg and meat. Jain requires both vegetarian classification and a positive Jain flag. Eggetarian accepts egg and vegetarian dishes. Allergy checks are limited to the provided metadata. They cannot verify kitchen cross-contact or missing ingredient labels.

## Assumptions and trade-offs

- Travel is great-circle distance divided by 25 km/h, rounded up to a minute. Prep happens in parallel, so the basket uses the slowest line. Coordinates are optional. Text addresses alone use the documented city centre, without geocoding. No delivery fee or tax is added.
- The dataset snapshot's is_open flag controls availability. The simulator derives status from elapsed time on reads. Every 30 seconds an order advances one stage. A restart cannot lose a scheduled timer. Cancellation is available through ACCEPTED. The local SSE handler polls every two seconds. The production Worker polls every four seconds. Both stop at a terminal state.
- SQLite WAL and short immediate write transactions suit a single persistent host. The local Python server uses process-local locks and rate limits. Hosted requests use D1 revisions and shared rate limits instead. Public evaluation accounts need retention controls for long-term operation.
- The demo uses bearer tokens in browser session storage and no cross-origin API access. Deploy over HTTPS. Protect the database volume, limit public guest traffic at the edge and use a dedicated limited-spend key if enabling model calls.
- The deterministic language path is deliberately bounded. Free-form language, uncommon restrictions and complex group orders require more work. Guest sessions do not automatically transfer to signed-in accounts.


## Delivery visualisation

An authenticated stream supplies order status and placement time. The client interpolates rider movement within that stage and never declares delivery on its own. Reopening a trip or reloading the page restores progress from the server. The map uses public restaurant and city-centre coordinates for tile and route requests. An illustrated fallback keeps the tracker usable during a provider outage. The displayed route is a simulation and may differ from the distance estimate for a custom address.
