"""The Python SDK is meant to reach everything `lizard` the CLI reaches.

These cover the pieces that were missing or wrong, with httpx stubbed -- no network.
"""
from __future__ import annotations

import json

import httpx
import pytest

import lizard as lz

API = "https://api.parity.invalid"
KW = {"api_key": "liz_test", "api_url": API}


class _Res:
    """Minimal httpx.Response stand-in, enough for what the SDK reads."""

    def __init__(self, body, status: int = 200):
        self._body = body
        self.status_code = status
        self.content = json.dumps(body).encode()

    @property
    def is_success(self) -> bool:
        return self.status_code < 400

    def read(self) -> bytes:
        return self.content

    def json(self):
        return self._body

    @property
    def text(self) -> str:
        return json.dumps(self._body)


class _Recorder(list):
    """The recorded requests, plus the queue of responses to answer them with."""

    def __init__(self):
        super().__init__()
        self.queue: list[_Res] = []


@pytest.fixture
def calls(monkeypatch):
    """Record every request; answer each from a queue the test seeds."""
    recorded = _Recorder()

    def _record(method: str):
        def fn(url, *a, **kw):
            body = kw.get("json")
            if body is None and kw.get("content"):
                body = json.loads(kw["content"])
            recorded.append({"method": method, "url": str(url), "body": body})
            return recorded.queue[min(len(recorded) - 1, len(recorded.queue) - 1)]
        return fn

    for m in ("get", "post", "put", "delete", "patch"):
        monkeypatch.setattr(httpx, m, _record(m.upper()))
        monkeypatch.setattr(
            httpx.Client, m,
            lambda self, url, *a, _m=m, **kw: _record(_m.upper())(url, *a, **kw),
        )

    return recorded


def seed(calls, *responses):
    calls.queue.extend(_Res(*r) if isinstance(r, tuple) else _Res(r) for r in responses)


# ── region ────────────────────────────────────────────────────────────────────

def test_volume_create_sends_region(calls):
    seed(calls, {"id": "v1", "name": "data"})
    lz.Volume.create("p1", "data", size_gb=3, region="us-east-1", **KW)
    assert calls[0]["body"]["region"] == "us-east-1"
    assert calls[0]["body"]["sizeGb"] == 3


def test_volume_get_or_create_sends_region(calls):
    seed(calls, {"id": "v1", "name": "data"})
    lz.Volume.get_or_create("p1", "data", region="eu-west-lim-a", **KW)
    assert calls[0]["body"]["region"] == "eu-west-lim-a"
    assert calls[0]["body"]["getOrCreate"] is True


def test_sandbox_create_sends_region(calls):
    seed(calls, {"sandboxId": "s1"})
    lz.Sandbox.create("codex", project_id="p1", region="us-east-1", **KW)
    assert calls[0]["body"]["region"] == "us-east-1"


def test_sandbox_create_omits_region_so_the_volume_decides(calls):
    seed(calls, {"sandboxId": "s1"})
    lz.Sandbox.create("codex", project_id="p1", volume_name="data", **KW)
    assert "region" not in calls[0]["body"]
    assert calls[0]["body"]["volumeName"] == "data"


def test_sandbox_create_defaults_to_us_east_1(calls):
    seed(calls, {"sandboxId": "s1"})
    lz.Sandbox.create("codex", project_id="p1", **KW)
    assert calls[0]["body"]["region"] == "us-east-1"


def test_sandbox_create_omits_the_default_region_with_a_snapshot(calls):
    seed(calls, {"sandboxId": "s1"})
    lz.Sandbox.create("base", project_id="p1", snapshot_id="snap1", **KW)
    assert "region" not in calls[0]["body"]


_PAUSED = ({"error": "New sandboxes are not available in US East (Virginia).", "code": "region_unavailable"}, 503)


def test_sandbox_create_asks_again_when_the_default_region_is_paused(calls):
    seed(calls, _PAUSED, {"sandboxId": "s1"})
    sandbox = lz.Sandbox.create("codex", project_id="p1", **KW)
    assert sandbox.sandbox_id == "s1"
    assert len(calls) == 2
    assert calls[0]["body"]["region"] == "us-east-1"
    assert "region" not in calls[1]["body"]


def test_sandbox_create_does_not_move_a_named_region(calls):
    seed(calls, _PAUSED)
    with pytest.raises(lz.LizardError, match="not available"):
        lz.Sandbox.create("codex", project_id="p1", region="us-east-1", **KW)
    assert len(calls) == 1


# ── connect ───────────────────────────────────────────────────────────────────

def test_connect_reads_instead_of_resuming(calls):
    # resume is a hard 501 on every sandbox; connecting must not touch it.
    seed(calls, {"sandboxId": "s1", "template": "codex"})
    sb = lz.Sandbox.connect("s1", **KW)
    assert sb.sandbox_id == "s1"
    assert len(calls) == 1
    assert calls[0]["method"] == "GET"
    assert calls[0]["url"] == f"{API}/api/sandboxes/s1"
    assert "resume" not in calls[0]["url"]


def test_connect_propagates_404(calls):
    seed(calls, ({"error": "Sandbox not found"}, 404))
    with pytest.raises(lz.NotFoundError):
        lz.Sandbox.connect("gone", **KW)


# ── provisioning surfaces ─────────────────────────────────────────────────────

def test_workspace_create(calls):
    seed(calls, {"id": "w1", "name": "u-1", "slug": "u-1"})
    ws = lz.Lizard(**KW).workspaces.create(name="u-1")
    assert ws.id == "w1"
    assert calls[0]["method"] == "POST"
    assert calls[0]["body"] == {"name": "u-1"}


def test_workspace_delete_is_empty_only_by_default(calls):
    seed(calls, {})
    lz.Lizard(**KW).workspaces.delete("w1")
    assert calls[0]["url"] == "/api/workspaces/w1?requireEmpty=true"


def test_workspace_delete_force_drops_the_guard(calls):
    seed(calls, {})
    lz.Lizard(**KW).workspaces.delete("w1", force=True)
    assert calls[0]["url"] == "/api/workspaces/w1"


def test_api_key_scopes_fold_into_one_array(calls):
    seed(calls, {"id": "k1", "name": "k", "key": "liz_secret", "scopes": []})
    key = lz.Lizard(**KW).api_keys.create(name="k", workspaces=["w1"], projects=["p1"])
    assert key.key == "liz_secret"
    assert calls[0]["body"]["scopes"] == [
        {"type": "workspace", "id": "w1"},
        {"type": "project", "id": "p1"},
    ]


def test_regions_and_balance(calls):
    seed(calls, [{"id": "us-east-1"}], {"plan": "payg", "status": "active",
                                        "balanceCents": -5, "hourlyRateCents": 22})
    client = lz.Lizard(**KW)
    assert client.regions.list()[0].id == "us-east-1"
    assert client.billing.balance().hourly_rate_cents == 22


CAPACITY = {
    "enabled": True, "at": "2026-12-07T10:00:00.000Z",
    "account": {"vcpuActive": 4, "vcpuLimit": 8, "jobsActive": 1, "jobsLimit": 2, "vcpuQueued": 4,
                "jobsQueued": 1, "oldestQueueWaitSeconds": 12, "trial": False},
    "sizes": [
        {"size": "small", "label": "lizard-small-ubuntu-2404", "vcpus": 2, "active": 0, "queued": 0,
         "oldestQueueWaitSeconds": None, "available": 0, "limitedBy": "account-jobs"},
        {"size": "medium", "label": "lizard-medium-ubuntu-2404", "vcpus": 4, "active": 1, "queued": 1,
         "oldestQueueWaitSeconds": 12, "available": 0, "limitedBy": "account-jobs"},
    ],
    "pool": {"vcpus": 234, "vcpuUsed": 174, "vcpuFree": 60, "updatedAt": None, "regions": []},
}


def test_github_actions_capacity(calls):
    seed(calls, CAPACITY)
    cap = lz.Lizard(**KW).github_actions.capacity()
    assert calls[0]["url"] == "/api/gha/capacity" and calls[0]["method"] == "GET"
    assert cap.jobs_limit == 2 and cap.oldest_queue_wait_seconds == 12
    medium = cap.size("medium")
    assert medium.queued == 1 and medium.available == 0 and medium.limited_by == "account-jobs"
    assert cap.size("lizard-small-ubuntu-2404").size == "small"
    assert cap.pool["vcpuFree"] == 60


def test_subscription_is_parsed(calls):
    seed(calls, {"plan": "pro", "status": "trialing", "isOwner": False, "priceCents": 1900, "taxIncluded": True,
                 "includedCents": 1900,
                 "trial": {"eligible": False, "days": 7, "creditCents": 500, "promoCode": "ROST", "endsAt": 2,
                           "usedCents": 120, "remainingCents": 380},
                 "period": {"kind": "trial", "start": 1, "end": 2, "includedCents": 500, "usedCents": 120,
                            "overageCents": 0, "billedOverageCents": 0, "unbilledOverageCents": 0,
                            "nextOverageChargeAtCents": None},
                 "nextCharge": {"at": 2, "amountCents": 1900}, "cancelAt": None, "pastDue": False,
                 "openInvoiceUrl": None, "paymentMethod": None, "limits": {"tier": "trial", "replicasPerApp": 1},
                 "checkoutAvailable": True})
    sub = lz.Lizard(**KW).billing.subscription(workspace_id="w 1")
    assert calls[0]["url"] == "/api/billing/subscription?workspaceId=w+1"
    assert isinstance(sub, lz.Subscription)
    assert (sub.plan, sub.status, sub.is_owner) == ("pro", "trialing", False)
    assert sub.trial.remaining_cents == 380 and sub.trial.promo_code == "ROST"
    assert sub.period.kind == "trial" and sub.period.used_cents == 120
    assert sub.next_charge == {"at": 2, "amountCents": 1900}
    assert sub.limits == {"tier": "trial", "replicasPerApp": 1}


def test_subscription_without_a_plan(calls):
    seed(calls, {"plan": "none", "status": "none", "trial": {"eligible": True, "days": 7, "creditCents": 500},
                 "period": None, "nextCharge": None, "checkoutAvailable": True})
    sub = lz.Lizard(**KW).billing.subscription()
    assert calls[0]["url"] == "/api/billing/subscription"
    assert sub.period is None and sub.trial.eligible and sub.trial.days == 7


def test_checkout_start_now_cancel_resume(calls):
    seed(calls,
         {"url": "https://checkout.test/cs_1", "sessionId": "cs_1", "trialDays": 7, "trialCreditCents": 500},
         {"status": "requires_action", "invoiceUrl": "https://invoice.test/i"},
         {"cancelAt": 1791800000000},
         {"cancelAt": None})
    billing = lz.Lizard(**KW).billing
    session = billing.start_checkout()
    assert (session.url, session.session_id, session.trial_days, session.trial_credit_cents) == \
        ("https://checkout.test/cs_1", "cs_1", 7, 500)
    now = billing.start_pro_now()
    assert (now.status, now.invoice_url) == ("requires_action", "https://invoice.test/i")
    assert billing.cancel() == 1791800000000
    assert billing.resume() is None
    assert [(c["method"], c["url"], c["body"]) for c in calls] == [
        ("POST", "/api/billing/subscription/checkout", {}),
        ("POST", "/api/billing/subscription/start-now", {}),
        ("POST", "/api/billing/subscription/cancel", {}),
        ("POST", "/api/billing/subscription/resume", {}),
    ]


def test_checkout_for_a_tier_and_change_tier(calls):
    seed(calls,
         {"url": "https://checkout.test/cs_2", "sessionId": "cs_2", "trialDays": None, "trialCreditCents": None},
         {"status": "upgraded", "tier": "pro_99", "pendingTier": None, "effectiveAt": 1791200000000, "invoiceUrl": None},
         {"status": "scheduled", "tier": "pro_99", "pendingTier": "pro", "effectiveAt": 1791800000000, "invoiceUrl": None})
    billing = lz.Lizard(**KW).billing
    assert billing.start_checkout(tier="pro_99").session_id == "cs_2"
    up = billing.change_tier("pro_99")
    assert isinstance(up, lz.TierChange) and (up.status, up.tier, up.pending_tier) == ("upgraded", "pro_99", None)
    down = billing.change_tier("pro")
    assert (down.status, down.pending_tier, down.effective_at) == ("scheduled", "pro", 1791800000000)
    assert [(c["method"], c["url"], c["body"]) for c in calls] == [
        ("POST", "/api/billing/subscription/checkout", {"tier": "pro_99"}),
        ("POST", "/api/billing/subscription/tier", {"tier": "pro_99"}),
        ("POST", "/api/billing/subscription/tier", {"tier": "pro"}),
    ]


def test_subscription_reads_the_tiers(calls):
    seed(calls, {"plan": "pro", "status": "active", "tier": "pro_499", "pendingTier": "pro_199", "priceCents": 49900,
                 "includedCents": 49900, "tiers": [
                     {"tier": "pro", "priceCents": 1900, "includedCents": 1900, "sandboxVcpu": 40, "trial": True,
                      "available": True, "soldOut": False},
                     {"tier": "pro_99", "priceCents": 9900, "includedCents": 9900, "sandboxVcpu": 220, "trial": False,
                      "available": True, "soldOut": False},
                     {"tier": "pro_199", "priceCents": 19900, "includedCents": 19900, "sandboxVcpu": 440, "trial": False,
                      "available": True, "soldOut": False},
                     {"tier": "pro_499", "priceCents": 49900, "includedCents": 49900, "sandboxVcpu": 1200, "trial": False,
                      "available": True, "soldOut": True}],
                 "limits": {"tier": "pro_499", "replicasPerApp": 5, "sandboxVcpu": 1200, "maxSandboxCpus": 16}})
    sub = lz.Lizard(**KW).billing.subscription()
    assert (sub.tier, sub.pending_tier, sub.price_cents) == ("pro_499", "pro_199", 49900)
    assert [(t.tier, t.price_cents, t.sandbox_vcpu, t.trial) for t in sub.tiers] == [
        ("pro", 1900, 40, True), ("pro_99", 9900, 220, False), ("pro_199", 19900, 440, False), ("pro_499", 49900, 1200, False)]
    assert [t.sold_out for t in sub.tiers] == [False, False, False, True]
    assert sub.limits["sandboxVcpu"] == 1200


def test_tiers_from_an_older_server_are_not_sold_out(calls):
    seed(calls, {"plan": "pro", "status": "active", "tiers": [{"tier": "pro", "priceCents": 1900, "available": True}]})
    assert lz.Lizard(**KW).billing.subscription().tiers[0].sold_out is False


def test_pro_10x_and_pro_25x_ids_are_sent_as_they_are(calls):
    seed(calls,
         {"url": "https://checkout.test/cs_3", "sessionId": "cs_3", "trialDays": None, "trialCreditCents": None},
         {"status": "upgraded", "tier": "pro_199", "pendingTier": None, "effectiveAt": 1791200000000, "invoiceUrl": None},
         {"status": "upgraded", "tier": "pro_499", "pendingTier": None, "effectiveAt": 1791200000000, "invoiceUrl": None})
    billing = lz.Lizard(**KW).billing
    assert billing.start_checkout(tier="pro_199").session_id == "cs_3"
    assert billing.change_tier("pro_199").tier == "pro_199"
    assert billing.change_tier("pro_499").tier == "pro_499"
    assert [(c["url"], c["body"]) for c in calls] == [
        ("/api/billing/subscription/checkout", {"tier": "pro_199"}),
        ("/api/billing/subscription/tier", {"tier": "pro_199"}),
        ("/api/billing/subscription/tier", {"tier": "pro_499"}),
    ]


def test_promo_returns_the_trial(calls):
    seed(calls, {"status": "pending_payment_method", "code": "ROST", "creditCents": 10000, "expiresAt": None,
                 "balanceCents": 0, "trialDays": 31, "trialCreditCents": 10000, "appliesTo": "next_checkout"})
    out = lz.Lizard(**KW).billing.redeem_promo("ROST")
    assert isinstance(out, lz.PromoRedemption)
    assert (out.trial_days, out.trial_credit_cents, out.applies_to) == (31, 10000, "next_checkout")


def test_promo_from_an_older_server(calls):
    seed(calls, {"status": "applied", "creditCents": 2500, "expiresAt": None, "balanceCents": 3000})
    out = lz.Lizard(**KW).billing.redeem_promo("OLD")
    assert (out.credit_cents, out.balance_cents, out.trial_days, out.applies_to) == (2500, 3000, None, None)


def test_removed_billing_methods_are_gone():
    billing = lz.Lizard(**KW).billing
    for gone in ("purchase", "auto_topup", "set_auto_topup", "run_auto_topup", "x402_quote", "pay_x402",
                 "payment_status", "setup_payment_method"):
        assert not hasattr(billing, gone)


def test_transactions_query_is_built_from_options(calls):
    seed(calls, {"items": [], "nextCursor": None})
    lz.Lizard(**KW).billing.transactions(limit=5, include_usage=True)
    assert calls[0]["url"] == "/api/billing/transactions?limit=5&includeUsage=1"


# ── volume resize ─────────────────────────────────────────────────────────────

_VOL = {"id": "v1", "projectId": "p1", "name": "my data", "sizeGb": 20,
        "status": "ready", "createdAt": 1, "sizeEnforced": True}


def test_volume_resize_patches_by_encoded_name(calls):
    seed(calls, _VOL)
    info = lz.Volume.resize("p1", "my data/x", 20, **KW)
    assert len(calls) == 1
    assert calls[0]["method"] == "PATCH"
    assert calls[0]["url"] == f"{API}/api/projects/p1/volumes/my%20data%2Fx"
    assert calls[0]["body"] == {"sizeGb": 20}
    assert isinstance(info, lz.VolumeInfo)
    assert info.size_gb == 20
    assert info.size_enforced is True


def test_volume_resize_to_on_a_held_volume(calls):
    seed(calls, _VOL)
    info = lz.Volume("v1", name="data", **KW).resize_to("p1", 3)
    assert calls[0]["method"] == "PATCH"
    assert calls[0]["url"] == f"{API}/api/projects/p1/volumes/v1"
    assert calls[0]["body"] == {"sizeGb": 3}
    assert info.id == "v1"


def test_project_bound_volumes_resize(calls):
    seed(calls, [{"id": "p_rsz", "name": "rsz-proj", "slug": "rsz-proj"}], _VOL)
    lz.Lizard(project="rsz-proj", **KW).volumes.resize("scratch", 12)
    assert calls[-1]["method"] == "PATCH"
    assert calls[-1]["url"] == f"{API}/api/projects/p_rsz/volumes/scratch"
    assert calls[-1]["body"] == {"sizeGb": 12}


def test_volume_resize_keeps_the_error_code(calls):
    seed(calls, ({"error": "Volume too full to shrink", "code": "volume_too_full_to_shrink"}, 409))
    with pytest.raises(lz.ConflictError) as ei:
        lz.Volume.resize("p1", "data", 1, **KW)
    assert ei.value.code == "volume_too_full_to_shrink"
    assert ei.value.status_code == 409
    assert str(ei.value) == "Volume too full to shrink"


def test_volume_resize_timeout_is_timeout_error_with_code(calls):
    seed(calls, ({"error": "Resize timed out", "code": "volume_resize_timeout"}, 504))
    with pytest.raises(lz.TimeoutError) as ei:
        lz.Volume.resize("p1", "data", 50, **KW)
    assert ei.value.code == "volume_resize_timeout"


def test_platform_client_errors_keep_the_code_too(calls):
    seed(calls, ({"error": "No capacity", "code": "volume_capacity_unavailable"}, 503))
    with pytest.raises(lz.LizardError) as ei:
        lz.Lizard(**KW).regions.list()
    assert ei.value.code == "volume_capacity_unavailable"
    assert ei.value.status_code == 503
    assert "No capacity" in str(ei.value)


# ── payment required (HTTP 402) ───────────────────────────────────────────────

_PAY = {
    "error": "INSUFFICIENT_CREDITS",
    "code": "PAYMENT_REQUIRED",
    "status": "trial_available",
    "message": "Start your 7-day Pro trial with $5 in credits to deploy. No charge today, then $19/month.",
    "subscribeUrl": "https://lizard.build/profile/account-billing?subscribe=1",
    "billingUrl": "https://lizard.build/profile/account-billing",
    "topupUrl": "https://lizard.build/profile/account-credits",
    "balanceCents": 0,
    "availableCents": 100,
}


def test_429_is_limit_exceeded_with_the_usage(calls):
    usage = {"runningSandboxes": 0, "cpuVcpus": 0.04, "memoryMb": 172, "measuredAt": 1}
    seed(calls, ({"error": "This workspace is using 172 of 128 MB of memory, its limit.", "code": "WORKSPACE_USAGE_LIMIT",
                  "usage": usage, "limits": {"maxMemoryMb": 128}}, 429))
    with pytest.raises(lz.LimitExceededError) as ei:
        lz.Lizard(**KW).projects.create(workspace_id="w1", name="x")
    err = ei.value
    assert isinstance(err, lz.LizardError)
    assert (err.status_code, err.code, err.usage, err.limits) == (429, "WORKSPACE_USAGE_LIMIT", usage, {"maxMemoryMb": 128})
    seed(calls, ({"error": "Your account can start 6 sandboxes per minute.", "code": "SANDBOX_RATE_LIMITED", "retryAfterS": 40}, 429))
    with pytest.raises(lz.LimitExceededError) as ei:
        lz.Lizard(**KW).regions.list()
    assert (ei.value.code, ei.value.retry_after_s) == ("SANDBOX_RATE_LIMITED", 40)
    seed(calls, ({"error": "Your plan runs up to 40 vCPU of Sandboxes at once. 38 are in use and this sandbox needs 4.",
                  "code": "SANDBOX_LIMIT_REACHED", "tier": "pro", "unit": "vcpu", "limit": 40, "running": 38, "needed": 4}, 429))
    with pytest.raises(lz.LimitExceededError) as ei:
        lz.Lizard(**KW).regions.list()
    e = ei.value
    assert (e.code, e.unit, e.limit, e.running, e.needed, e.tier) == ("SANDBOX_LIMIT_REACHED", "vcpu", 40, 38, 4, "pro")


def test_402_is_payment_required_with_the_links(calls):
    seed(calls, (_PAY, 402))
    with pytest.raises(lz.PaymentRequiredError) as ei:
        lz.Lizard(**KW).projects.create(workspace_id="w1", name="x")
    err = ei.value
    assert isinstance(err, lz.LizardError)
    assert err.status_code == 402
    assert err.code == "PAYMENT_REQUIRED"
    assert err.message == _PAY["message"] == str(err)
    assert err.payment_status == "trial_available"
    assert err.subscribe_url == _PAY["subscribeUrl"]
    assert err.billing_url == _PAY["billingUrl"]
    assert err.url == _PAY["subscribeUrl"]


def test_402_from_an_older_server(calls):
    seed(calls, ({"error": "INSUFFICIENT_CREDITS", "status": "frozen", "message": "Your credits are used up.",
                  "topupUrl": _PAY["topupUrl"]}, 402))
    with pytest.raises(lz.PaymentRequiredError) as ei:
        lz.Lizard(**KW).regions.list()
    assert ei.value.code == "INSUFFICIENT_CREDITS"
    assert ei.value.message == "Your credits are used up."
    assert ei.value.billing_url is None
    assert ei.value.url == _PAY["topupUrl"]


@pytest.mark.parametrize("status,url", [
    ("past_due", _PAY["billingUrl"]),
    ("trial_credits_used", _PAY["billingUrl"]),
    ("subscription_required", _PAY["subscribeUrl"]),
])
def test_402_points_at_the_right_page(calls, status, url):
    seed(calls, ({**_PAY, "status": status}, 402))
    with pytest.raises(lz.PaymentRequiredError) as ei:
        lz.Lizard(**KW).regions.list()
    assert ei.value.url == url


def test_402_unpaid_invoice_links_the_invoice(calls):
    seed(calls, ({"error": "UNPAID_INVOICE", "message": "Pay your open invoice before starting Pro again",
                  "invoiceUrl": "https://invoice.stripe.com/i/x"}, 402))
    with pytest.raises(lz.PaymentRequiredError) as ei:
        lz.Lizard(**KW).regions.list()
    assert ei.value.code == "UNPAID_INVOICE"
    assert ei.value.url == "https://invoice.stripe.com/i/x"


def test_coded_billing_errors_keep_sentence_and_code(calls):
    seed(calls, ({"error": "ALREADY_SUBSCRIBED", "message": "This account already has Pro"}, 409))
    with pytest.raises(lz.ConflictError) as ei:
        lz.Lizard(**KW).projects.create(workspace_id="w1", name="x")
    assert str(ei.value) == "This account already has Pro"
    assert ei.value.code == "ALREADY_SUBSCRIBED"


def test_set_limits_sends_only_what_is_passed_and_reads_disk(calls):
    seed(calls, {"limits": {"maxRunningSandboxes": None, "maxCpuVcpus": None, "maxMemoryMb": None, "maxDiskGb": 20},
                 "usage": {"runningSandboxes": 0, "cpuVcpus": 0, "memoryMb": 0, "diskGb": 3.5, "measuredAt": None}})
    got = lz.Lizard(**KW).workspaces.set_limits("w1", max_disk_gb=20, max_cpu_vcpus=None)
    assert calls[0]["body"] == {"maxDiskGb": 20, "maxCpuVcpus": None}
    assert (got.max_disk_gb, got.disk_gb) == (20, 3.5)
