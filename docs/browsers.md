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
| `timeoutMinutes` | `timeout_minutes` | Stop the browser after this many minutes. Default 60; `0` means no limit. |
| `solveCaptchas` | `solve_captchas` | Solve CAPTCHAs automatically. Default on. |
| `viewport` | `viewport` | `{ width, height }` in pixels. |
| `fixedViewport` | `fixed_viewport` | Pages always render at the viewport size, whatever size your code asks for. Default on. |
| `allowResizing` | `allow_resizing` | Your code may resize the browser window over CDP. Default off. Sites can notice a resized window. |
| `environment` | `environment` | Start with one of the project's [environments](sandboxes.md#environments), by name or id: its variables, agent instructions and GitHub repositories. `'default'`, or left out, is the project's own; `'none'` starts with none of it. Anyone with the browser's URLs can read them. |
| `agents` | `agents` | The coding agents signed in on the browser's machine with the project's logins, such as `['claude', 'codex']`. Leave it out for every connected agent; `[]` is none |
| `metadata` | `metadata` | Labels to find the browser by later, such as `{ job: 'crawl-42' }`: up to 10 keys, each key up to 64 characters and each value up to 256. |
| `idempotencyKey` | `idempotency_key` | Makes a launch safe to retry: a second request with the same key within 24 hours returns the browser the first one started instead of starting another. 1 to 128 characters, sent as the `Idempotency-Key` header. |
| `projectId` | `project_id` | The project the browser belongs to. |

Each browser reports `pricePerHour` (Python: `price_per_hour`), how long it has run in `durationSeconds` (`duration_seconds`), and what that has cost so far in `browserCost` (`browser_cost`, USD, proxy traffic not included). The `metadata` it was started with comes back too.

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

`list()` returns one page, running browsers first and then the newest. `status` is `'running'`, `'stopped'` or `'all'` (the default). `metadata` keeps the browsers whose labels match all of the filters: a value matches that value, and `true` (Python: `None` or `True`) matches any browser that has the key. `limit` sets the page size, from 1 to 100 (default 50).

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

Files the browser downloads are saved on its machine. `downloads()` lists the finished ones, newest first, with `name`, `size` (bytes) and `modifiedAt` (`modified_at`). `download(name)` returns a file's bytes, up to 15 MB.

`upload(name, data)` puts a file of up to 25 MB into the browser's `~/Uploads` folder and returns its `path` there, for a file input. `data` is bytes, or text that is sent as UTF-8. The file name is made safe: letters, digits, `._-+()@` and spaces are kept, anything else becomes `_`. The answer's `name` is the name the file got.

```ts
import { readFile, writeFile } from 'node:fs/promises'

const { path } = await browser.upload('invoice.pdf', await readFile('invoice.pdf'))
await page.setInputFiles('input[type=file]', path)

for (const f of await browser.downloads()) await writeFile(f.name, await browser.download(f.name))
```

```python
from pathlib import Path

upload = browser.upload("invoice.pdf", Path("invoice.pdf").read_bytes())
page.set_input_files("input[type=file]", upload.path)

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
await lizard.browsers.profiles.list({ query: 'linked' }) // names containing "linked"
for await (const p of lizard.browsers.profiles.iterate()) console.log(p.name)
await lizard.browsers.profiles.get('linkedin')          // by id or name
await lizard.browsers.profiles.rename('linkedin', 'linkedin-work')
await lizard.browsers.profiles.delete('linkedin-work')
```

Python:

```python
profile = lizard.browsers.profiles.create(name="linkedin")  # no name: a random one
browser = lizard.browsers.create(profile="linkedin")
lizard.browsers.profiles.list(query="linked")              # names containing "linked"
for p in lizard.browsers.profiles.iterate():
    print(p.name)
lizard.browsers.profiles.get("linkedin")                   # by id or name
lizard.browsers.profiles.rename("linkedin", "linkedin-work")
lizard.browsers.profiles.delete("linkedin-work")
```

Pass `country` (and `city`) to `profiles.create()` and its browsers go out from there whenever `browsers.create()` names no place. A profile reports `inUseBy` (Python: `in_use_by`), the id of the browser using it, or null. `profiles.list()` returns one page of profiles, newest first; it takes `query` (part of the name, any case), `limit` and `cursor`. `profiles.listPage()` (Python: `list_page()`) also returns the next cursor, and `profiles.iterate()` follows every page.

## Errors

Errors carry the server's `code` and message, and nothing else:

| Code | HTTP | Error class | When |
| --- | --- | --- | --- |
| `PROFILE_IN_USE` | 409 | `ConflictError` | Another running browser uses the profile. Stop it first. |
| `PROFILE_NOT_FOUND` | 404 | `NotFoundError` | No profile with that id or name. |
| `PROFILE_NAME_TAKEN` | 409 | `ConflictError` | A profile with that name already exists. |
| `BROWSER_START_FAILED` | 502 | `LizardError` | Chrome did not start. Try again. |
| `PROXY_NOT_CONFIGURED` | 503 | `LizardError` | Residential proxies are not available right now. |
| `CITY_NOT_FOUND` | 400 | `LizardError` | No residential proxies in a city with that name. `cities()` lists them. |
| `CITY_BUSY` | 503 | `LizardError` | No address is free in that city right now. Try again, or pick another city. |
| `CITIES_NOT_AVAILABLE` | 503 | `LizardError` | Cities cannot be used right now. Pass only the country. |
| `IDEMPOTENCY_IN_PROGRESS` | 409 | `ConflictError` | The first launch with this `idempotencyKey` is still starting. Retry shortly. |
| `INVALID_IDEMPOTENCY_KEY` | 400 | `LizardError` | The key is empty or longer than 128 characters. |
| `BROWSER_NOT_RUNNING` | 409 | `ConflictError` | A proxy change, download or upload on a browser that is not running. |
| `NO_LIZARD_PROXY` | 409 | `ConflictError` | `rotate` on a browser without a residential proxy country. Pass a country instead. |
| `DOWNLOAD_NOT_FOUND` | 404 | `NotFoundError` | No downloaded file with that name. |
| `FILE_TOO_LARGE` | 413 | `LizardError` | The upload is over 25 MB. The SDK refuses it before sending. |

TypeScript has the HTTP status in `err.status`, Python in `err.status_code`.
