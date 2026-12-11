"""The page the crawler's User-Agent points to (plan v4, V4-4)."""

import httpx
from fastapi import FastAPI

from pharmavique.bootstrap import api_bot
from pharmavique.offers.infrastructure.fetch import USER_AGENT


async def test_the_bot_page_names_the_crawler_says_what_it_reads_and_how_to_reach_us() -> None:
    app = FastAPI()
    app.include_router(api_bot.router)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        page = await client.get("/bot")

    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert "PharmaviqueBot/0.1" in page.text
    assert "/bot" in USER_AGENT
    assert "robots.txt" in page.text
    assert "github.com/Eslamusamaaa/Pharmavique/issues" in page.text
    assert "@" not in page.text  # no personal email (owner's decision)
