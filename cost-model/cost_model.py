"""Keystone LLM cost model.

Keystone consumes models as a managed per-token API (Azure AI Foundry, AWS Bedrock, or
OpenRouter for non-confidential work), behind LiteLLM (docs/adr/0015). LLM cost is *usage*:
tokens per turn x turns per year x price. Most apps are OpenUI data and functional apps
(docs/adr/0016), whose output is a short OpenUI Lang view plus metric queries, not code;
the Next.js "custom app" variant keeps the template ladder.

Data apps add a second cost line that is usually bigger than the LLM: warehouse compute on
the firm's data platforms (dashboard queries and scheduled pipelines, docs/adr/0017-0018).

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

# --- OpenUI apps (data + functional): the coder writes OpenUI Lang + metric queries --------
# The component catalog and metric catalog sit in the cached prefix.
OPENUI_NEW = [CLASSIFY, ("coder", 3_000, 12_000, 0, 2_500)]
OPENUI_EDIT = [("coder", 2_000, 12_000, 0, 800)]
APP_MIX = {"openui": 0.90, "nextjs": 0.10}   # share of builder turns by app variant
COPILOT = {"questions_per_day": 5_000, "call": ("coder", 2_000, 6_000, 0, 400)}  # "ask this dashboard"

# --- Warehouse compute on the firm's data platforms (assumptions; replace with metering) ---
WAREHOUSE = {
    "dashboard_views_per_day": 15_000,
    "queries_per_view": 6,
    "cache_hit_rate": 0.80,          # Cube result cache + pre-aggregations
    "usd_per_uncached_query": 0.01,  # small aggregate query on a serverless SQL warehouse
    "scheduled_pipelines": 600,      # ~20% of ~3k data apps have an Airflow pipeline
    "usd_per_pipeline_run": 2.00,    # job cluster minutes per daily run
    "pipeline_runs_per_year": 365,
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


# --- Retrieval (ADR-0020): embedding the corpora; retrieved context is already in the prompts ---
RAG = {
    "chunks": 3_000_000,            # catalog + templates + document collections, year 1
    "tokens_per_chunk": 500,
    "weekly_churn": 0.05,           # share of chunks re-embedded each week (changes, ACL-only changes excluded)
    "queries_per_day": 25_000,      # agent + copilot + document-app searches
    "tokens_per_query": 30,
    "usd_per_1m_embed_tokens": 0.02,  # assumed managed embedding price; batch API for re-indexing
}


def rag_cost_per_year(r=RAG, a=ASSUMPTIONS):
    m = r["usd_per_1m_embed_tokens"] / 1e6
    initial = r["chunks"] * r["tokens_per_chunk"] * m
    churn = r["chunks"] * r["weekly_churn"] * 52 * r["tokens_per_chunk"] * m
    queries = r["queries_per_day"] * a["working_days_per_year"] * r["tokens_per_query"] * m
    return {"initial": initial, "reembed": churn, "queries": queries, "total": initial + churn + queries}


def openui_cost_per_turn(caching=True, a=ASSUMPTIONS):
    s = a["new_app_share_of_turns"]
    new = sum(call_cost(*c, caching=caching) for c in OPENUI_NEW)
    edit = sum(call_cost(*c, caching=caching) for c in OPENUI_EDIT)
    return s * new + (1 - s) * edit


def keystone_llm_cost_per_year(scale=1.0, caching=True, a=ASSUMPTIONS):
    """Builder turns at the app-variant mix + the in-app copilot."""
    per_turn = (APP_MIX["openui"] * openui_cost_per_turn(caching)
                + APP_MIX["nextjs"] * cost_per_turn("template_first", caching))
    copilot = COPILOT["questions_per_day"] * a["working_days_per_year"] * call_cost(*COPILOT["call"], caching=caching)
    return scale * (turns_per_year() * per_turn + copilot)


def warehouse_cost_per_year(scale=1.0, w=WAREHOUSE, a=ASSUMPTIONS):
    queries = w["dashboard_views_per_day"] * w["queries_per_view"] * a["working_days_per_year"]
    dashboards = queries * (1 - w["cache_hit_rate"]) * w["usd_per_uncached_query"]
    pipelines = w["scheduled_pipelines"] * w["pipeline_runs_per_year"] * w["usd_per_pipeline_run"]
    return {"dashboards": scale * dashboards, "pipelines": scale * pipelines,
            "total": scale * (dashboards + pipelines)}


def edit_share_of_spend(scenario="template_first", a=ASSUMPTIONS):
    edit = sum(call_cost(*c) for c in EDIT_TURN[scenario]) * (1 - a["new_app_share_of_turns"])
    return edit / cost_per_turn(scenario)


def report():
    a = ASSUMPTIONS
    print(f"AI turns/year: {turns_per_year():,.0f}\n")
    for scale in (1, 10):
        print(f"== Next.js variant (template ladder), {scale}x ==")
        for s in ("template_first", "no_templates"):
            print(f"  {s:15} ${cost_per_turn(s):.4f}/turn | ${cost_per_year(s, scale):>11,.0f}/yr "
                  f"| without prompt caching ${cost_per_year(s, scale, caching=False):>11,.0f}/yr")
        saved = cost_per_year("no_templates", scale) - cost_per_year("template_first", scale)
        print(f"  templates save ${saved:,.0f}/yr "
              f"({cost_per_year('no_templates', scale) / cost_per_year('template_first', scale):.1f}x)\n")
    print("== Keystone as designed: 90% OpenUI apps, 10% Next.js, plus in-app copilot ==")
    for scale in (1, 10):
        llm, wh = keystone_llm_cost_per_year(scale), warehouse_cost_per_year(scale)
        print(f"  {scale:>2}x  LLM ${llm:>11,.0f}/yr | warehouse ${wh['total']:>11,.0f}/yr "
              f"(dashboards ${wh['dashboards']:,.0f}, pipelines ${wh['pipelines']:,.0f})")
    print(f"  OpenUI turn ${openui_cost_per_turn():.4f} vs Next.js turn ${cost_per_turn('template_first'):.4f} "
          f"({cost_per_turn('template_first') / openui_cost_per_turn():.1f}x cheaper)")
    rag = rag_cost_per_year()
    print(f"  Retrieval embeddings: ${rag['total']:,.0f}/yr (initial ${rag['initial']:,.0f}, "
          f"re-embedding ${rag['reembed']:,.0f}, queries ${rag['queries']:,.0f}); the index runs on existing Postgres")
    nocache = dict(WAREHOUSE, cache_hit_rate=0.0)
    print(f"  Without the Cube cache, dashboard queries would cost "
          f"${warehouse_cost_per_year(w=nocache)['dashboards']:,.0f}/yr instead of ${warehouse_cost_per_year()['dashboards']:,.0f}\n")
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
    # OpenUI is cheaper per turn than the Next.js ladder; the mix sums to 1; the cache helps.
    assert openui_cost_per_turn() < cost_per_turn("template_first")
    assert abs(sum(APP_MIX.values()) - 1) < 1e-9
    assert warehouse_cost_per_year(w=dict(WAREHOUSE, cache_hit_rate=0.0))["total"] > warehouse_cost_per_year()["total"]
    assert rag_cost_per_year()["total"] < 10_000   # ADR-0020: "well under $10k/yr"
    # Figures quoted in design.md §0 / §10.
    assert 60_000 < keystone_llm_cost_per_year() < 100_000
    assert 400_000 < warehouse_cost_per_year()["total"] < 560_000
    # Next.js ladder figures (~$166k vs ~$431k at 1x).
    assert 150_000 < cost_per_year("template_first") < 180_000
    assert 400_000 < cost_per_year("no_templates") < 460_000


if __name__ == "__main__":
    _checks()
    report()
