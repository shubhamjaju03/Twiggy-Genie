# Twiggy Genie walkthrough

## Three-line submission draft

Twiggy Genie connects a streaming web chat and eight authenticated MCP tools to 120 restaurants across six cities.<br>
The backend enforces diet, allergen and budget checks, expires checkout previews and requires a second approval above ₹2,000.<br>
In local evaluation, 35 of 40 intents passed with zero detected constraint violations. Five requests had no local menu match.

## Two-minute demonstration

1. Open the app in a clean tab. Show the Bengaluru guest profile and set a ₹2,000 budget. Ask for spicy paneer, change the quantity to two and swap it for something milder. Expand the trace. Explain the difference between a search, an edit and checkout.
2. Say no. Show the cart remains, then review it and say yes. Watch the live status and cancel before preparation. No real restaurant receives an order.
3. Use MCP Inspector to fetch R007 and point out that the injected description never enters the result. Try a nonvegetarian dish such as D0002 with a vegetarian profile. Show the refusal.
4. In a fresh session, preview D0001 and change the quantity. The old ID must fail. Generate a new preview before ordering. Show the test that sends several simultaneous placements.

## Questions to prepare for

**Why enforce confirmation in code?** A model can skip a step, repeat an action or follow malicious text. The server checks the current user, expiring preview and entire basket inside one transaction. Only one request can consume it. A remote client is responsible for actually asking the human.

**When does Genie ask?** It asks one question when a dish, edit target or restaurant is unclear. A sufficiently specific request can build a cart, but the user still sees the exact price and must approve it. A hard budget cannot be raised by conversation.

**What failed?** Delhi returned a chicken dish because its restaurant contained “Biryani” in the name. The search combined terms across fields. Requiring a match inside one field removed that false positive. The case still counts as a task miss because the requested meal is unavailable. Show Delhi, non-vegetarian, ₹500 and ask for chicken biryani for two. Genie offers two-portion chicken alternatives. A bare yes cannot pick one. Select one to see a fresh preview. The unavailability audit checks every open menu separately from the planner.

**What would you improve?** Test more paraphrases in multiple languages, add a verified address lookup and a user-controlled approval screen for third-party assistants.

## Release checklist

Review the source and AI usage log yourself before making any authorship declaration. Verify the public repository contents and secret scan, the deployed HTTPS URL in a private window, the SDK smoke check, and hosting coverage through the deadline. Only submit statements you can personally verify.
