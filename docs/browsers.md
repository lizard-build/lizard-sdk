# Lizard Browsers

Lizard Browsers are Chrome browsers in the cloud that your code drives over the Chrome DevTools Protocol (CDP), with Playwright, Puppeteer or any other CDP client. A browser can browse through a residential proxy in a chosen country or city, or through your own proxy, keep cookies and logins in a saved profile, and solve CAPTCHAs on its own.

Not every account has Lizard Browsers yet. Until yours does, every browser call fails with `NotFoundError` (HTTP 404).

## Start, use and stop a browser

`create()` returns once Chrome is running, usually in 2 to 15 seconds. The SDK waits up to 150 seconds for it. Connect to `cdpUrl` (Python: `cdp_url`) and stop the browser when you are done. Stopping saves the profile first, which can take about 10 seconds.

TypeScript:

```ts
import { Lizard } from '@lizard-build/sdk'
import { chromium } from 'playwright'

const lizard = new Lizard({ project: 'my-project' })
const browser = await lizard.browsers.create({ country: 'us', profile: 'new' })
try {
  const chrome = await chromium.connectOverCDP(browser.cdpUrl!)
  const context = chrome.contexts()[0]
  const page = context.pages()[0] ?? await context.newPage()
  await page.goto('https://example.com')
  console.log(await page.title())
  await chrome.close() // disconnects, so the script can exit
} finally {
  await browser.stop()
}
```

Puppeteer connects the same way: `puppeteer.connect({ browserWSEndpoint: browser.cdpUrl })`; end with `chrome.disconnect()`.

Python, where the browser is a context manager that stops it on exit:

```python
from lizard import Lizard
from playwright.sync_api import sync_playwright

lizard = Lizard(project="my-project")

with lizard.browsers.create(country="us", profile="new") as browser, sync_playwright() as p:
    chrome = p.chromium.connect_over_cdp(browser.cdp_url)
    context = chrome.contexts[0]
    page = context.pages[0] if context.pages else context.new_page()
    page.goto("https://example.com")
    print(page.title())
```

The Python SDK's calls block. In `asyncio` code, run them in a thread:

```python
import asyncio

from lizard import Lizard
from playwright.async_api import async_playwright

lizard = Lizard(project="my-project")

async def main():
    browser = await asyncio.to_thread(lizard.browsers.create, country="us")
    try:
        async with async_playwright() as p:
            chrome = await p.chromium.connect_over_cdp(browser.cdp_url)
            page = chrome.contexts[0].pages[0]
            await page.goto("https://example.com")
            print(await page.title())
    finally:
        await asyncio.to_thread(browser.stop)

asyncio.run(main())
```

New browsers and profiles go to the client's `project` when one is set; pass `projectId` (Python: `project_id`) to choose another.

`cdpUrl`, `liveUrl` and `desktopUrl` (Python: `cdp_url`, `live_url`, `desktop_url`) carry access tokens: anyone with one can control or watch the browser. Do not log them or put them in error reports. `liveUrl` is a page that shows the browser live; `desktopUrl` is the whole desktop it runs on. The SDK leaves all three out when a browser is printed (`console.log` in Node, `repr()` in Python).

## Options

| TypeScript | Python | Meaning |
| --- | --- | --- |
| `country` | `country` | Two-letter country code: browse through a residential proxy in that country. `countries()` lists them. `null` (Python: `None`) means no proxy. Leave it out to use the profile's country, if it has one. |
| `city` | `city` | A city of `country`, by its name in `cities('de')`: the residential proxy is in that city. |
| `proxy` | `proxy` | Your own proxy URL, such as `http://user:pass@host:port`. The browser reports it without the password. |
| `profile` | `profile` | The id (`bprof_...`) or name of a profile that exists, or `'new'` for a new profile with a random name such as `calm-otter`. |
| `size` | `size` | The machine the browser runs on: `'small'` (2 vCPU, 4 GB RAM, 20 GB disk), `'medium'` (default: 4 vCPU, 8 GB, 40 GB) or `'large'` (8 vCPU, 16 GB, 80 GB). |
| `timeoutMinutes` | `timeout_minutes` | Stop the browser after this many minutes, up to 10080 (7 days). Default 60; `0` means no limit. |
| `solveCaptchas` | `solve_captchas` | Solve reCAPTCHA v2 and Cloudflare Turnstile automatically. Default on. See [CAPTCHAs](#captchas). |
| `viewport` | `viewport` | `{ width, height }` in pixels: 640 to 3840 by 480 to 2160. Default 1920 by 1080. |
| `fixedViewport` | `fixed_viewport` | Pages always render at the viewport size, whatever size your code asks for. Default on. |
| `allowResizing` | `allow_resizing` | Your code may resize the browser window over CDP. Default off. Sites can notice a resized window. |
| `metadata` | `metadata` | Labels to find the browser by later, such as `{ job: 'crawl-42' }`: up to 10 keys, each key up to 64 characters and each value up to 256. |
| `idempotencyKey` | `idempotency_key` | Makes a launch safe to retry: a second request with the same key within 24 hours returns the browser the first one started instead of starting another, also when that browser has stopped since (its `cdpUrl` is null then). 1 to 128 characters, sent as the `Idempotency-Key` header. |
| `projectId` | `project_id` | The project the browser belongs to. |

Each browser reports `pricePerHour` (Python: `price_per_hour`), how long it has run in `durationSeconds` (`duration_seconds`), and what that has cost so far in `browserCost` (`browser_cost`, USD, proxy traffic not included). The `metadata` it was started with comes back too.

## CAPTCHAs

With `solveCaptchas` on, a browser solves the reCAPTCHA v2 and Cloudflare Turnstile widgets of the pages it opens. A widget that lets the browser through by itself is left alone; an invisible reCAPTCHA is solved only when its pictures appear. The answer goes where the page expects it: into the form's hidden field and to the widget's callback. A solve takes from a few seconds to a minute and a half. hCaptcha is not solved: open `liveUrl` and solve it by hand. reCAPTCHA v3 has nothing to solve; it scores the visit.

The page's `<html>` element says how it goes: `data-lizard-captcha` is `solving`, `solved` or `failed`, and `data-lizard-captcha-error` says why it failed. Wait for it before you submit a form:

```ts
await page.waitForSelector('html[data-lizard-captcha="solved"], html[data-lizard-captcha="failed"]', { state: 'attached', timeout: 180_000 })
```

A widget that passed by itself sets nothing, so on pages where that can happen wait for the form's own field (`[name="g-recaptcha-response"]`, `[name="cf-turnstile-response"]`) to have a value instead.

## Proxy traffic

Residential proxy traffic is billed per GB on top of the browser's time. What the browser sends counts as well as what it receives. `countries()` returns the price as `proxyPricePerGb` (Python: `proxy_price_per_gb`) and says whether proxies are available right now (`proxiesAvailable` / `proxies_available`). Each browser reports its traffic so far in `proxyBytes` (`proxy_bytes`) and what that has cost in `proxyCost` (`proxy_cost`, USD). Both are read once a minute and when the browser stops. Your own proxy and no proxy cost nothing.

To browse from one city, pass `city` with `country`. `cities('de')` lists the names, and `citiesAvailable` (`cities_available`) in `countries()` says whether cities can be used right now. A browser keeps its home IP address in a city for up to 24 hours. Any residential address can change earlier, when the device behind it goes offline.

```ts
await lizard.browsers.cities('de') // ['Berlin', 'Munich', ...]
const browser = await lizard.browsers.create({ country: 'de', city: 'Berlin' })
```

```python
lizard.browsers.cities("de")  # ["Berlin", "Munich", ...]
browser = lizard.browsers.create(country="de", city="Berlin")
```

## Playwright and Puppeteer

- Logins of a profile are in the browser's first context: `chrome.contexts()[0]`. A context you make with `newContext()` starts empty and is not saved.
- `chrome.close()` only disconnects your code. The browser runs, and is billed, until `browser.stop()` or its time limit.
- Console messages arrive as text: `msg.text()` works, but `msg.args()` holds that text and not the page's objects.
- `pageerror` events never arrive. To see a page's errors, listen for `error` in the page itself.

## Manage browsers

| TypeScript | Python |
| --- | --- |
| `lizard.browsers.create(opts)` | `lizard.browsers.create(**opts)` |
| `lizard.browsers.list({ projectId, status, metadata, limit, cursor })` | `lizard.browsers.list(project_id=..., status=..., metadata=..., limit=..., cursor=...)` |
| `lizard.browsers.listPage(opts)` | `lizard.browsers.list_page(...)` |
| `lizard.browsers.iterate(opts)` | `lizard.browsers.iterate(...)` |
| `lizard.browsers.get(id)` | `lizard.browsers.get(id)` |
| `lizard.browsers.stop(id)` or `browser.stop()` | `lizard.browsers.stop(id)`, `browser.stop()` or `with ... as browser:` |
| `lizard.browsers.countries()` | `lizard.browsers.countries()` |
| `lizard.browsers.cities('de')` | `lizard.browsers.cities("de")` |
| `lizard.browsers.limits({ projectId })` | `lizard.browsers.limits(project_id=...)` |

`list()`, `iterate()` and `get()` return the same browser objects as `create()`, so `stop()` and the methods below work on them too.

### Find browsers

`list()` returns one page, running browsers first and then the newest, from every project you can reach; pass `projectId` (Python: `project_id`) for one project. `status` is `'running'`, `'stopped'` or `'all'` (the default). `metadata` keeps the browsers whose labels match all of the filters: a value matches that value, and `true` (Python: `None` or `True`) matches any browser that has the key. `limit` sets the page size, from 1 to 100 (default 50).

`listPage()` (Python: `list_page()`) also returns the cursor of the next page, or null on the last page. `iterate()` follows the cursors for you:

```ts
const page = await lizard.browsers.listPage({ status: 'running', metadata: { job: 'crawl-42' } })
// page.browsers, page.nextCursor

for await (const b of lizard.browsers.iterate({ metadata: { team: true } })) {
  console.log(b.id, b.status, b.browserCost)
}
```

```python
browsers, next_cursor = lizard.browsers.list_page(status="running", metadata={"job": "crawl-42"})

for b in lizard.browsers.iterate(metadata={"team": None}):
    print(b.id, b.status, b.browser_cost)
```

### Limits

Browsers are sandboxes, so they count toward the account's limit on running sandboxes. `limits()` returns `running` (the browsers running now) and the account limit: `runningLimit` (Python: `running_limit`) when the account is limited by the number of running sandboxes, or `vcpuLimit` (`vcpu_limit`) when it is limited by vCPU. `unit` says which: `'sandboxes'` or `'vcpu'`.

## Change the proxy while it runs

`getProxy()` (Python: `get_proxy()`) returns how a browser goes out: `mode` (`'lizard'` for a residential proxy, `'custom'` for your own, `'direct'`), `country`, `city`, `proxy` (without its password) and `exitIp` (`exit_ip`), the IP address websites see. The exit IP is checked from the browser's machine at the time of the call, so the call can take a few seconds. The exit IP is null when it could not be checked.

`setProxy()` (Python: `set_proxy()`) changes the proxy of a running browser. Pass exactly one change:

| TypeScript | Python | Change |
| --- | --- | --- |
| `setProxy({ rotate: true })` or `rotateProxy()` | `set_proxy(rotate=True)` or `rotate_proxy()` | A new residential IP in the same country, and city if it has one. |
| `setProxy({ country: 'de' })` | `set_proxy(country="de")` | A residential proxy in another country. Add `city` for one city of it. |
| `setProxy({ mode: 'direct' })` | `set_proxy(direct=True)` | No proxy. |
| `setProxy({ proxy: 'http://user:pass@host:port' })` | `set_proxy(proxy="http://user:pass@host:port")` | Your own proxy. |

The browser's language and time zone match the country it goes out from and follow each change, in open pages too. A change to another country takes a second or two. A Playwright context with its own `locale` or `timezoneId` keeps them.

Connections that are already open keep their route; new ones use the new proxy. On a `Browser` object the methods update the object. On `lizard.browsers` they take the browser id first and return the browser as it is after the change.

```ts
await browser.rotateProxy()
console.log((await browser.getProxy()).exitIp)
```

```python
browser.rotate_proxy()
print(browser.get_proxy().exit_ip)
```

## Downloads and uploads

Files the browser downloads are saved on its machine. `downloads()` lists the finished ones, newest first, with `name`, `size` (bytes) and `modifiedAt` (`modified_at`). `download(name)` returns a file's bytes. When two downloads have the same name, the plain name is the newest and the older one becomes `report (1).pdf`.

Playwright's `download.path()` and `download.saveAs()` look for the file on your own machine and fail with `ENOENT`, because the file is on the browser's. Wait for the `download` event and `await download.failure()`, then get the file with `browser.download(download.suggestedFilename())`.

`upload(name, data)` puts a file of up to 25 MB into the browser's `~/Uploads` folder and returns its `path` there. Puppeteer's `uploadFile(path)` and CDP's `DOM.setFileInputFiles` take that path. Playwright does not need it: `setInputFiles` sends a file from your own machine (up to 50 MB), and refuses a path that exists only in the browser. `data` is bytes, or text that is sent as UTF-8. The file name is made safe: letters and digits of any language, `._-+()@` and spaces are kept, anything else becomes `_`. The answer's `name` is the name the file got.

```ts
import { readFile, writeFile } from 'node:fs/promises'

// Playwright
await page.setInputFiles('input[type=file]', 'invoice.pdf')

// Puppeteer
const { path } = await browser.upload('invoice.pdf', await readFile('invoice.pdf'))
await (await page.$('input[type=file]')).uploadFile(path)

for (const f of await browser.downloads()) await writeFile(f.name, await browser.download(f.name))
```

```python
from pathlib import Path

page.set_input_files("input[type=file]", "invoice.pdf")  # a file on your machine

for f in browser.downloads():
    Path(f.name).write_bytes(browser.download(f.name))
```

On `lizard.browsers` the same methods take the browser id first: `downloads(id)`, `download(id, name)`, `upload(id, name, data)`. They work only while the browser runs.

## Profiles

A profile keeps cookies, logins and local storage between browsers. Only one running browser can use a profile at a time. `create({ profile: 'linkedin' })` does not make the profile: create it first, or pass `'new'`.

TypeScript:

```ts
const profile = await lizard.browsers.profiles.create({ name: 'linkedin' }) // no name: a random one
const browser = await lizard.browsers.create({ profile: 'linkedin' })
// ... use it, then stop it: a profile in use cannot be deleted
await browser.stop()
await lizard.browsers.profiles.list({ query: 'linked' }) // names containing "linked"
for await (const p of lizard.browsers.profiles.iterate()) console.log(p.name)
await lizard.browsers.profiles.get('linkedin')          // by id or name
await lizard.browsers.profiles.update('linkedin', { country: 'us' }) // null: no country
await lizard.browsers.profiles.rename('linkedin', 'linkedin-work')
await lizard.browsers.profiles.delete('linkedin-work')
```

Python:

```python
profile = lizard.browsers.profiles.create(name="linkedin")  # no name: a random one
with lizard.browsers.create(profile="linkedin") as browser:
    ...  # use it; a profile in use cannot be deleted
lizard.browsers.profiles.list(query="linked")              # names containing "linked"
for p in lizard.browsers.profiles.iterate():
    print(p.name)
lizard.browsers.profiles.get("linkedin")                   # by id or name
lizard.browsers.profiles.update("linkedin", country="us")   # None: no country
lizard.browsers.profiles.rename("linkedin", "linkedin-work")
lizard.browsers.profiles.delete("linkedin-work")
```

Pass `country` (and `city`) to `profiles.create()` and its browsers go out from there whenever `browsers.create()` names no place; `profiles.update()` changes that later. Names are per project: a name is looked up in the client's `project`, else in the account's default project, and `projectId` (Python: `project_id`) names another. An id works from any project. A profile reports `lastLocation` (`last_location`), where its last browser went out from, and `inUseBy` (Python: `in_use_by`), the id of the browser using it, or null. `profiles.list()` returns one page of profiles, newest first, from every project you can reach unless you pass `projectId`; it takes `query` (part of the name, any case), `limit` and `cursor`. `profiles.listPage()` (Python: `list_page()`) also returns the next cursor, and `profiles.iterate()` follows every page.

## Errors

Errors carry the server's `code` and message, and nothing else:

| Code | HTTP | Error class | When |
| --- | --- | --- | --- |
| `PROFILE_IN_USE` | 409 | `ConflictError` | A running browser uses the profile, so it cannot be used again or deleted. Stop that browser first. |
| `PROFILE_NOT_FOUND` | 404 | `NotFoundError` | No profile with that id or name. |
| `PROFILE_NAME_TAKEN` | 409 | `ConflictError` | A profile with that name already exists. |
| `INVALID_NAME` | 400 | `LizardError` | A profile cannot be called `new` or start with `bprof_`. |
| `INVALID_REQUEST` | 400 | `LizardError` | An option has a wrong value; the message says which. |
| `SANDBOX_LIMIT_REACHED` | 429 | `LimitExceededError` | The account runs as many sandboxes as it may. Stop one first. |
| `BROWSER_START_FAILED` | 502 | `LizardError` | Chrome did not start, twice in a row. Try again in a minute. |
| `BROWSER_STOPPED` | 409 | `ConflictError` | The browser was stopped while it was starting. |
| `PROFILE_STORAGE_GONE` | 409 | `ConflictError` | The profile's storage was deleted. Delete the profile and make a new one. |
| `PROXY_NOT_CONFIGURED` | 503 | `LizardError` | Residential proxies are not available right now. |
| `PROXY_NOT_WORKING` | 400 | `LizardError` | Nothing answers through your own proxy. Check its address and password. |
| `INVALID_PROXY` | 400 | `LizardError` | The proxy is not an `http://`, `https://` or `socks5://` URL. |
| `COUNTRY_NOT_AVAILABLE` | 503 | `LizardError` | There is no residential proxy in that country right now. |
| `CITY_NOT_FOUND` | 400 | `LizardError` | No residential proxies in a city with that name. `cities()` lists them. |
| `CITY_BUSY` | 503 | `LizardError` | No address is free in that city right now. Try again, or pick another city. |
| `CITIES_NOT_AVAILABLE` | 503 | `LizardError` | Cities cannot be used right now. Pass only the country. |
| `IDEMPOTENCY_IN_PROGRESS` | 409 | `ConflictError` | The first launch with this `idempotencyKey` is still starting. Retry shortly. |
| `IDEMPOTENCY_KEY_REUSED` | 409 | `ConflictError` | This key already launched a browser with other options. Use a new key. |
| `INVALID_IDEMPOTENCY_KEY` | 400 | `LizardError` | The key is empty or longer than 128 characters. |
| `BROWSER_NOT_RUNNING` | 409 | `ConflictError` | A proxy change, download or upload on a browser that is not running. |
| `NO_LIZARD_PROXY` | 409 | `ConflictError` | `rotate` on a browser without a residential proxy country. Pass a country instead. |
| `DOWNLOAD_NOT_FOUND` | 404 | `NotFoundError` | No downloaded file with that name. |
| `FILE_TOO_LARGE` | 413 | `LizardError` | The upload is over 25 MB. The SDK refuses it before sending. |

TypeScript has the HTTP status in `err.status`, Python in `err.status_code`.
