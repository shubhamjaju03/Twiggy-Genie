"""Run the official Python SDK against a live Twiggy deployment."""

import asyncio
import sys

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def check(base):
    async with httpx.AsyncClient(timeout=45) as http:
        token = await http.post(
            base + "/api/eval/token",
            json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
        )
        http.headers["Authorization"] = "Bearer " + token.raise_for_status().json()["token"]
        async with streamable_http_client(base + "/mcp", http_client=http) as (read, write, _):
            async with ClientSession(read, write) as client:
                await client.initialize()
                assert len((await client.list_tools()).tools) == 8

                async def call(name, **args):
                    reply = await client.call_tool(name, args)
                    if reply.isError:
                        raise RuntimeError(reply.content[0].text)
                    print(name, "OK")
                    return reply.structuredContent

                await call("search_restaurants", max_price=300, max_eta=30, min_spice=4)
                await call("get_menu", restaurant_id="R001")
                await call("add_to_cart", dish_id="D0001")
                await call("view_cart")
                preview = await call("preview_order")
                print("Simulated checkout:", preview["total"], "INR", preview["restaurant"])
                if input("Place this simulated order and cancel it? [yes/no] ").lower() != "yes":
                    return
                order = await call("place_order", confirmation_id=preview["confirmation_id"])
                await call("track_order", order_id=order["order_id"])
                await call("cancel_order", order_id=order["order_id"])


if __name__ == "__main__":
    asyncio.run(check(sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:8000"))
