"""`GET /bot`: the page the pharmacy crawler's User-Agent links to (plan v4, V4-4).

A site operator who sees `PharmaviqueBot/0.1` in their logs reads here what it fetches, how it
behaves and how to reach us. Contact goes through the public repository, never a personal email.
"""

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

__all__ = ["router"]

router = APIRouter(include_in_schema=False)

_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>PharmaviqueBot</title>
<style>
body { font-family: system-ui, sans-serif; max-width: 42rem; margin: 2rem auto; padding: 0 1rem;
       line-height: 1.6; color: #1d1d1f; }
code { background: #f2f2f2; padding: 0 .25rem; }
section[dir="rtl"] { margin-top: 2rem; }
</style>
</head>
<body>
<h1>PharmaviqueBot</h1>
<p>User-Agent: <code>PharmaviqueBot/0.1 (+https://pharmavique.vercel.app/bot)</code></p>
<p>Pharmavique is a drug information service for Saudi Arabia built on the Saudi Food and Drug
Authority's public register. This crawler reads the public product pages of online pharmacies'
<strong>medicine</strong> sections: the product name, price, availability and picture, so each
product can be linked to its SFDA registration number.</p>
<h2>How it behaves</h2>
<ul>
<li>It reads <code>robots.txt</code> first and never fetches a path it disallows. If
<code>robots.txt</code> cannot be read, it fetches nothing from that site in that run.</li>
<li>One request at a time, at least 2 seconds apart, longer if <code>Crawl-delay</code> asks.</li>
<li>A 401, 403 or 429 answer stops it for that site for the rest of the run. It never retries
around a block, never changes its User-Agent, never uses proxies, never solves a CAPTCHA and never
signs in.</li>
<li>It does not read search, cart, checkout, account or prescription pages.</li>
</ul>
<h2>Contact</h2>
<p>To ask a question, or to ask us to stop or slow down on your site, open an issue at
<a href="https://github.com/Eslamusamaaa/Pharmavique/issues">github.com/Eslamusamaaa/Pharmavique/issues</a>.
To stop it at once, disallow <code>PharmaviqueBot</code> in your <code>robots.txt</code>: the next
run honours it.</p>
<section dir="rtl" lang="ar">
<h2>بالعربي</h2>
<p>هذا البرنامج يقرأ صفحات الأدوية العامة في مواقع الصيدليات: اسم المنتج وسعره وتوفره وصورته،
عشان نربط كل منتج برقم تسجيله في الهيئة العامة للغذاء والدواء. يلتزم بملف <code>robots.txt</code>،
ويرسل طلب واحد كل ثانيتين على الأقل، ويوقف على طول لو الموقع رد بـ 401 أو 403 أو 429.
لو تبي نوقفه عن موقعك، افتح طلب على الرابط اللي فوق أو امنع <code>PharmaviqueBot</code>
في <code>robots.txt</code>.</p>
</section>
</body>
</html>
"""


@router.get("/bot", response_class=HTMLResponse)
async def bot_page() -> HTMLResponse:
    return HTMLResponse(_PAGE, headers={"Cache-Control": "public, max-age=3600"})
