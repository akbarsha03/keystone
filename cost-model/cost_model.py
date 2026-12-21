"""Keystone LLM cost model.

Keystone consumes models as a managed per-token API (Azure AI Foundry, AWS Bedrock, or
OpenRouter for non-confidential work), behind LiteLLM (docs/adr/0015). Cost is therefore
*usage*: tokens per turn x turns per year x price. This script turns the scale assumptions
and the generation-ladder token profiles into $/year, and shows what the two biggest levers
(templates and prompt caching) are worth.

Run:  python3 cost_model.py     # runs the self-checks, then prints the report
Change any number in the blocks below and rerun. Prices are assumptions: replace them with
the negotiated contract prices for the models the eval suite picks.
"""

# --- Scale assumptions (design.md §0) ---------------------------------------
ASSUMPTIONS = {
    "daily_active_builders": 2_000,
    "turns_per_builder_per_day": 8,
    "working_days_per_year": 250,
    "new_app_share_of_turns": 0.10,  # rest are edits to existing apps
}

# --- Token profile per AI turn: (model, fresh_in, cache_read_in, cache_write_in, out)
# "coder" = frontier coding model; "router" = small fast model for classify/select/grade.
CLASSIFY = ("router", 2_000, 0, 0, 500)
NEW_APP_RUNGS = {
    1: [CLASSIFY],                                            # instantiate template
    2: [CLASSIFY, ("coder", 2_000, 8_000, 0, 3_000)],         # generators + small diff
    3: [CLASSIFY, ("coder", 4_000, 16_000, 0, 5_000)],        # template + LLM diff
    4: [CLASSIFY, ("coder", 25_000, 60_000, 5_000, 45_000)],  # from scratch + 2 fix loops
}
EDIT_TURN = {
    "template_first": [("coder", 3_000, 12_000, 0, 3_000)],   # reads a ~2k context card
    "no_templates": [("coder", 10_000, 20_000, 0, 4_000)],    # reads raw files
}
RUNG_MIX = {
    "template_first": {1: 0.25, 2: 0.45, 3: 0.20, 4: 0.10},
    "no_templates": {4: 1.00},
}

# --- Prices, $ per 1M tokens (assumptions; same order on Foundry, Bedrock, OpenRouter) --
PRICES = {"coder": {"in": 2.00, "out": 10.00}, "router": {"in": 0.10, "out": 0.50}}
CACHE_READ, CACHE_WRITE = 0.05, 1.25  # x input price (provider prompt caching)


def call_cost(model, fresh, cread, cwrite, out, caching=True):
    p = PRICES[model]
    if not caching:  # every cached token is paid as a fresh input token
        fresh, cread, cwrite = fresh + cread + cwrite, 0, 0
    return (fresh * p["in"] + cread * p["in"] * CACHE_READ
            + cwrite * p["in"] * CACHE_WRITE + out * p["out"]) / 1_000_000


def cost_per_turn(scenario, caching=True, a=ASSUMPTIONS):
    """Average $ per AI turn over the new-app / edit mix."""
    new = sum(share * sum(call_cost(*c, caching=caching) for c in NEW_APP_RUNGS[r])
              for r, share in RUNG_MIX[scenario].items())
    edit = sum(call_cost(*c, caching=caching) for c in EDIT_TURN[scenario])
    s = a["new_app_share_of_turns"]
    return s * new + (1 - s) * edit


def turns_per_year(a=ASSUMPTIONS):
    return a["daily_active_builders"] * a["turns_per_builder_per_day"] * a["working_days_per_year"]


def cost_per_year(scenario, scale=1.0, caching=True):
    return turns_per_year() * scale * cost_per_turn(scenario, caching)


def edit_share_of_spend(scenario="template_first", a=ASSUMPTIONS):
    edit = sum(call_cost(*c) for c in EDIT_TURN[scenario]) * (1 - a["new_app_share_of_turns"])
    return edit / cost_per_turn(scenario)


def report():
    a = ASSUMPTIONS
    print(f"AI turns/year: {turns_per_year():,.0f}\n")
    for scale in (1, 10):
        print(f"== {scale}x design point ==")
        for s in ("template_first", "no_templates"):
            print(f"  {s:15} ${cost_per_turn(s):.4f}/turn | ${cost_per_year(s, scale):>11,.0f}/yr "
                  f"| without prompt caching ${cost_per_year(s, scale, caching=False):>11,.0f}/yr")
        saved = cost_per_year("no_templates", scale) - cost_per_year("template_first", scale)
        print(f"  templates save ${saved:,.0f}/yr "
              f"({cost_per_year('no_templates', scale) / cost_per_year('template_first', scale):.1f}x)\n")
    per_builder = cost_per_year("template_first") / a["daily_active_builders"] / 12
    print(f"Per daily-active builder: ~${per_builder:.2f}/month (template-first, caching on)")
    print(f"Edits are {1 - a['new_app_share_of_turns']:.0%} of turns and "
          f"{edit_share_of_spend():.0%} of spend: diff edits and context cards matter most.")


def _checks():
    for s, mix in RUNG_MIX.items():
        assert abs(sum(mix.values()) - 1) < 1e-9, s
    out = [sum(c[4] for c in NEW_APP_RUNGS[r]) for r in sorted(NEW_APP_RUNGS)]
    assert out == sorted(out), "rungs must generate more output as they climb"
    # Templates are cheaper at any scale; caching never costs more than no caching.
    for k in (1, 10):
        assert cost_per_year("template_first", k) < cost_per_year("no_templates", k)
        for s in RUNG_MIX:
            assert cost_per_year(s, k) <= cost_per_year(s, k, caching=False)
    # Price overrides flow through: doubling the coder price raises the cost.
    base = cost_per_year("template_first")
    PRICES["coder"]["out"] *= 2
    try:
        assert cost_per_year("template_first") > base
    finally:
        PRICES["coder"]["out"] /= 2
    # Reproduces the figures quoted in design.md §10 (~$166k vs ~$431k at 1x).
    assert 150_000 < cost_per_year("template_first") < 180_000
    assert 400_000 < cost_per_year("no_templates") < 460_000


if __name__ == "__main__":
    _checks()
    report()
