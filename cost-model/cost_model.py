"""Keystone LLM cost model.

Keystone self-hosts open-weight models on GPUs (docs/adr/0012). Self-hosted cost is
*capacity*: GPUs sized for the peak hour, plus an HA floor, paid 24/7. This script sizes
that fleet from the scale assumptions and compares it with what the same token volume
would cost on a per-token managed API (the road not taken), so the trade-off is explicit.

Run:  python3 cost_model.py     # runs the self-checks, then prints the report
Change any number in the blocks below and rerun. Every figure is an assumption to be
replaced by benchmarks (tokens/s per replica) and contract prices (GPU $/hour).
"""
import math

# --- Scale assumptions (design.md §0) ---------------------------------------
ASSUMPTIONS = {
    "daily_active_builders": 2_000,
    "turns_per_builder_per_day": 8,
    "working_days_per_year": 250,
    "new_app_share_of_turns": 0.10,  # rest are edits to existing apps
    "peak_hour_share_of_daily_turns": 0.15,
}

# --- Token profile per AI turn: (model, fresh_in, cache_read_in, cache_write_in, out)
# "coder" = large open-weight coding model; "router" = small model for classify/select.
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

# --- Self-hosted GPU fleet (assumptions to benchmark in the spike) -----------
GPU = {
    "usd_per_gpu_hour": 6.0,          # H100-class, 3-yr reserved (Azure ND H100 v5; AWS: p5)
    "coder_gpus_per_replica": 8,      # large MoE coder, FP8, one 8-GPU node
    "coder_output_tps_per_replica": 5_000,  # aggregate decode tokens/s at our latency target
    "router_gpus_per_replica": 1,
    "router_output_tps_per_replica": 3_000,
    "headroom": 1.5,                  # peak-hour buffer
    "min_replicas": 2,                # HA floor per model
    "hours_per_year": 8_760,          # reserved capacity is paid 24/7
}
# ponytail: sizes on decode throughput only; prefill is mostly absorbed by prefix caching.
# Add a prefill term if benchmarks show long uncached prompts dominate.

# --- Per-token managed API, for comparison only (Claude list prices, $/1M tokens)
API_PRICES = {"coder": {"in": 2.00, "out": 10.00}, "router": {"in": 0.10, "out": 0.50}}
CACHE_READ, CACHE_WRITE = 0.05, 1.25  # x input price


def _calls(scenario, kind):
    if kind == "edit":
        return EDIT_TURN[scenario]
    return [c for r, share in RUNG_MIX[scenario].items() for c in NEW_APP_RUNGS[r]]


def output_tokens_per_turn(scenario, model, a=ASSUMPTIONS):
    """Average output tokens of `model` per AI turn, over the new-app/edit mix."""
    new = sum(share * sum(c[4] for c in NEW_APP_RUNGS[r] if c[0] == model)
              for r, share in RUNG_MIX[scenario].items())
    edit = sum(c[4] for c in EDIT_TURN[scenario] if c[0] == model)
    s = a["new_app_share_of_turns"]
    return s * new + (1 - s) * edit


def turns_per_year(a=ASSUMPTIONS):
    return a["daily_active_builders"] * a["turns_per_builder_per_day"] * a["working_days_per_year"]


def peak_turns_per_second(a=ASSUMPTIONS, scale=1.0):
    daily = a["daily_active_builders"] * a["turns_per_builder_per_day"] * scale
    return daily * a["peak_hour_share_of_daily_turns"] / 3600


def replicas(scenario, model, scale=1.0, g=GPU):
    tps = peak_turns_per_second(scale=scale) * output_tokens_per_turn(scenario, model) * g["headroom"]
    return max(g["min_replicas"], math.ceil(tps / g[f"{model}_output_tps_per_replica"]))


def gpu_fleet(scenario, scale=1.0, g=GPU):
    coder = replicas(scenario, "coder", scale, g) * g["coder_gpus_per_replica"]
    router = replicas(scenario, "router", scale, g) * g["router_gpus_per_replica"]
    gpus = coder + router
    return {"coder_gpus": coder, "router_gpus": router, "gpus": gpus,
            "usd_per_year": gpus * g["usd_per_gpu_hour"] * g["hours_per_year"]}


def api_call_cost(model, fresh, cread, cwrite, out):
    p = API_PRICES[model]
    return (fresh * p["in"] + cread * p["in"] * CACHE_READ
            + cwrite * p["in"] * CACHE_WRITE + out * p["out"]) / 1_000_000


def api_cost_per_year(scenario, scale=1.0, a=ASSUMPTIONS):
    s = a["new_app_share_of_turns"]
    new = sum(share * sum(api_call_cost(*c) for c in NEW_APP_RUNGS[r])
              for r, share in RUNG_MIX[scenario].items())
    edit = sum(api_call_cost(*c) for c in EDIT_TURN[scenario])
    return turns_per_year() * scale * (s * new + (1 - s) * edit)


def breakeven_coder_tps(scenario="template_first", scale=10.0):
    """Coder tokens/s per replica at which self-hosting matches the API at `scale`."""
    for tps in range(1_000, 200_001, 500):
        g = dict(GPU, coder_output_tps_per_replica=tps)
        if gpu_fleet(scenario, scale, g)["usd_per_year"] <= api_cost_per_year(scenario, scale):
            return tps
    return None


def report():
    print(f"AI turns/year: {turns_per_year():,.0f}   peak turns/s: {peak_turns_per_second():.2f}\n")
    for scale in (1, 10):
        print(f"== {scale}x design point ==")
        for s in ("template_first", "no_templates"):
            f = gpu_fleet(s, scale)
            print(f"  {s:15} coder out/turn {output_tokens_per_turn(s, 'coder'):>6,.0f} tok | "
                  f"GPUs {f['gpus']:>3} ({f['coder_gpus']} coder + {f['router_gpus']} router) | "
                  f"self-hosted ${f['usd_per_year']:>11,.0f}/yr | per-token API would be "
                  f"${api_cost_per_year(s, scale):>11,.0f}/yr")
        tf, nt = gpu_fleet("template_first", scale), gpu_fleet("no_templates", scale)
        print(f"  templates save {nt['gpus'] - tf['gpus']} GPUs = ${nt['usd_per_year'] - tf['usd_per_year']:,.0f}/yr\n")
    be = breakeven_coder_tps()
    print(f"Break-even at 10x: self-hosting matches the per-token API once one coder replica "
          f"sustains ~{be:,} output tokens/s (assumed {GPU['coder_output_tps_per_replica']:,})."
          if be else "No break-even within 200k tok/s per replica.")


def _checks():
    for s, mix in RUNG_MIX.items():
        assert abs(sum(mix.values()) - 1) < 1e-9, s
    out = [sum(c[4] for c in NEW_APP_RUNGS[r]) for r in sorted(NEW_APP_RUNGS)]
    assert out == sorted(out), "rungs must generate more output as they climb"
    # HA floor: year 1 never drops below min_replicas per model.
    f = gpu_fleet("template_first")
    assert f["coder_gpus"] >= GPU["min_replicas"] * GPU["coder_gpus_per_replica"]
    # Overrides must flow through: doubling throughput can never need more GPUs.
    fast = dict(GPU, coder_output_tps_per_replica=GPU["coder_output_tps_per_replica"] * 2)
    assert gpu_fleet("template_first", 10, fast)["gpus"] < gpu_fleet("template_first", 10)["gpus"]
    # Templates never need more GPUs than no templates, at any scale.
    for k in (1, 3, 10, 30):
        assert gpu_fleet("template_first", k)["gpus"] <= gpu_fleet("no_templates", k)["gpus"]
    # Comparison model still reproduces the earlier API figure (~$166k/yr).
    assert 150_000 < api_cost_per_year("template_first") < 180_000


if __name__ == "__main__":
    _checks()
    report()
