"""Keystone LLM cost model: scale assumptions -> $ per turn, $ per new app, $ per year.

Run:  python3 cost_model.py            # prints the report and runs the self-checks
Edit the ASSUMPTIONS / PRICES blocks to try other scenarios live.

All prices are Anthropic first-party list prices (USD per 1M tokens), as used in
docs/design.md §10. Microsoft Foundry (AWS: Bedrock) pricing and provisioned
throughput commitments differ; replace with contract prices before budgeting.
"""

# --- Prices per 1M tokens ----------------------------------------------------
PRICES = {
    "sonnet": {"in": 2.00, "out": 10.00},
    "haiku": {"in": 0.10, "out": 0.50},
}
CACHE_READ = 0.05   # x input price (cache hit)
CACHE_WRITE = 1.25  # x input price (5-min TTL write)

# --- Scale assumptions (design.md §0) ---------------------------------------
ASSUMPTIONS = {
    "daily_active_builders": 2_000,
    "turns_per_builder_per_day": 8,
    "working_days_per_year": 250,
    "new_app_share_of_turns": 0.10,  # rest are edits to existing apps
}

# --- Token profile per call: (model, fresh_in, cache_read_in, cache_write_in, out)
# Estimates; the pilot replaces them with real `usage` logs.
CLASSIFY = ("haiku", 2_000, 0, 0, 500)  # Haiku classify + extract spec

NEW_APP_RUNGS = {
    # rung: list of calls
    1: [CLASSIFY],                                       # instantiate template, no code tokens
    2: [CLASSIFY, ("sonnet", 2_000, 8_000, 0, 3_000)],   # generators + small diff
    3: [CLASSIFY, ("sonnet", 4_000, 16_000, 0, 5_000)],  # template + LLM diff on a few files
    4: [CLASSIFY, ("sonnet", 25_000, 60_000, 5_000, 45_000)],  # from scratch + 2 fix loops
}

# Follow-up edit turn. With templates, the model reads a ~2k-token context card
# instead of many files, so the uncached context is smaller.
EDIT_TURN = {
    "template_first": [("sonnet", 3_000, 12_000, 0, 3_000)],
    "no_templates": [("sonnet", 10_000, 20_000, 0, 4_000)],
}

# Share of new apps landing on each rung.
RUNG_MIX = {
    "template_first": {1: 0.25, 2: 0.45, 3: 0.20, 4: 0.10},
    "no_templates": {4: 1.00},
}


def call_cost(model, fresh_in, cache_read_in, cache_write_in, out):
    p = PRICES[model]
    return (
        fresh_in * p["in"]
        + cache_read_in * p["in"] * CACHE_READ
        + cache_write_in * p["in"] * CACHE_WRITE
        + out * p["out"]
    ) / 1_000_000


def calls_cost(calls):
    return sum(call_cost(*c) for c in calls)


def new_app_cost(scenario):
    return sum(share * calls_cost(NEW_APP_RUNGS[r]) for r, share in RUNG_MIX[scenario].items())


def yearly(scenario, a=ASSUMPTIONS):
    turns = a["daily_active_builders"] * a["turns_per_builder_per_day"] * a["working_days_per_year"]
    new_apps = turns * a["new_app_share_of_turns"]
    edits = turns - new_apps
    new_cost = new_apps * new_app_cost(scenario)
    edit_cost = edits * calls_cost(EDIT_TURN[scenario])
    return {
        "turns": turns,
        "new_apps": new_apps,
        "new_app_cost": new_cost,
        "edit_cost": edit_cost,
        "total": new_cost + edit_cost,
        "per_turn": (new_cost + edit_cost) / turns,
    }


def report():
    print("Cost per new app by rung")
    for r, calls in NEW_APP_RUNGS.items():
        print(f"  rung {r}: ${calls_cost(calls):.4f}")
    print()
    for s in ("template_first", "no_templates"):
        y = yearly(s)
        print(f"{s}:")
        print(f"  blended new app  ${new_app_cost(s):.3f}")
        print(f"  edit turn        ${calls_cost(EDIT_TURN[s]):.3f}")
        print(f"  per turn         ${y['per_turn']:.3f}")
        print(f"  per year         ${y['total']:,.0f}  ({y['turns']:,.0f} turns, {y['new_apps']:,.0f} new apps)")
    tf, nt = yearly("template_first")["total"], yearly("no_templates")["total"]
    print(f"\nTemplates save ${nt - tf:,.0f}/year ({nt / tf:.1f}x cheaper)")


def _checks():
    for s, mix in RUNG_MIX.items():
        assert abs(sum(mix.values()) - 1) < 1e-9, f"{s} rung mix must sum to 1"
    # Rungs must get strictly more expensive, or the ladder is mis-ordered.
    costs = [calls_cost(NEW_APP_RUNGS[r]) for r in sorted(NEW_APP_RUNGS)]
    assert costs == sorted(costs) and len(set(costs)) == len(costs)
    # design.md §10 claims: from scratch ~$0.55-0.65 incl. fix loops; template path ~$0.04.
    assert 0.45 <= calls_cost(NEW_APP_RUNGS[4]) <= 0.70
    assert 0.02 <= calls_cost(NEW_APP_RUNGS[2]) <= 0.06
    assert calls_cost(NEW_APP_RUNGS[1]) < 0.001
    # Known value: 1M Sonnet output tokens = $10.
    assert abs(call_cost("sonnet", 0, 0, 0, 1_000_000) - 10.0) < 1e-9
    assert yearly("template_first")["total"] < yearly("no_templates")["total"]


if __name__ == "__main__":
    _checks()
    report()
