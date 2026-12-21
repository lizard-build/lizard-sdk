# Lizard Browsers

Lizard Browsers are Chrome browsers in the cloud that your code drives over the Chrome DevTools Protocol (CDP), with Playwright, Puppeteer or any other CDP client. A browser can browse through a residential proxy in a chosen country or through your own proxy, keep cookies and logins in a saved profile, and solve CAPTCHAs on its own.

Not every account has Lizard Browsers yet. Until yours does, every browser call fails with `NotFoundError` (HTTP 404).

## Start, use and stop a browser

`create()` returns once Chrome is running, usually in 10 to 20 seconds. The SDK waits up to 150 seconds for it. Connect to `cdpUrl` (Python: `cdp_url`) and stop the browser when you are done. Stopping saves the profile first, which can take about 10 seconds.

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
} finally {
  await browser.stop()
}
```

Puppeteer connects the same way: `puppeteer.connect({ browserWSEndpoint: browser.cdpUrl })`.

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

`cdpUrl` and `liveUrl` (Python: `cdp_url`, `live_url`) carry access tokens: anyone with one can control or watch the browser. Do not log them or put them in error reports. `liveUrl` is a page that shows the browser live. The SDK leaves both out when a browser is printed (`console.log` in Node, `repr()` in Python).

## Options

| TypeScript | Python | Meaning |
| --- | --- | --- |
| `country` | `country` | Two-letter country code: browse through a residential proxy in that country. `countries()` lists them. |
| `proxy` | `proxy` | Your own proxy URL, such as `http://user:pass@host:port`. The browser reports it without the password. |
| `profile` | `profile` | A profile id (`bprof_...`) or name, or `'new'` for a new profile with a random name such as `calm-otter`. |
| `size` | `size` | `'small'`, `'medium'` (default) or `'large'`. |
| `timeoutMinutes` | `timeout_minutes` | Stop the browser after this many minutes. Default 60; `0` means no limit. |
| `solveCaptchas` | `solve_captchas` | Solve CAPTCHAs automatically. Default on. |
| `viewport` | `viewport` | `{ width, height }` in pixels. |
| `projectId` | `project_id` | The project the browser belongs to. |

Each browser reports `pricePerHour` (Python: `price_per_hour`). Residential proxy traffic is billed per GB on top of that: `countries()` returns the price as `proxyPricePerGb` (Python: `proxy_price_per_gb`) and says whether proxies are available right now (`proxiesAvailable` / `proxies_available`).

## Manage browsers

| TypeScript | Python |
| --- | --- |
| `lizard.browsers.create(opts)` | `lizard.browsers.create(**opts)` |
| `lizard.browsers.list({ projectId })` | `lizard.browsers.list(project_id=...)` |
| `lizard.browsers.get(id)` | `lizard.browsers.get(id)` |
| `lizard.browsers.stop(id)` or `browser.stop()` | `lizard.browsers.stop(id)`, `browser.stop()` or `with ... as browser:` |
| `lizard.browsers.countries()` | `lizard.browsers.countries()` |

`list()` and `get()` return the same browser objects as `create()`, so `stop()` works on them too.

## Profiles

A profile keeps cookies, logins and local storage between browsers. Only one running browser can use a profile at a time.

TypeScript:

```ts
const profile = await lizard.browsers.profiles.create({ name: 'linkedin' }) // no name: a random one
const browser = await lizard.browsers.create({ profile: 'linkedin' })
await lizard.browsers.profiles.list()
await lizard.browsers.profiles.get('linkedin')          // by id or name
await lizard.browsers.profiles.rename('linkedin', 'linkedin-work')
await lizard.browsers.profiles.delete('linkedin-work')
```

Python:

```python
profile = lizard.browsers.profiles.create(name="linkedin")  # no name: a random one
browser = lizard.browsers.create(profile="linkedin")
lizard.browsers.profiles.list()
lizard.browsers.profiles.get("linkedin")                   # by id or name
lizard.browsers.profiles.rename("linkedin", "linkedin-work")
lizard.browsers.profiles.delete("linkedin-work")
```

A profile reports `inUseBy` (Python: `in_use_by`), the id of the browser using it, or null.

## Errors

Errors carry the server's `code` and message, and nothing else:

| Code | HTTP | Error class | When |
| --- | --- | --- | --- |
| `PROFILE_IN_USE` | 409 | `ConflictError` | Another running browser uses the profile. Stop it first. |
| `PROFILE_NOT_FOUND` | 404 | `NotFoundError` | No profile with that id or name. |
| `PROFILE_NAME_TAKEN` | 409 | `ConflictError` | A profile with that name already exists. |
| `BROWSER_START_FAILED` | 502 | `LizardError` | Chrome did not start. Try again. |
| `PROXY_NOT_CONFIGURED` | 503 | `LizardError` | Residential proxies are not available right now. |

TypeScript has the HTTP status in `err.status`, Python in `err.status_code`.
