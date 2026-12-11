"""A single self-contained HTML report: squad, recommended XI on a pitch, transfers, backtest.

``fla squad report`` writes one file you can open in any browser, mail to a friend or
keep as that week's snapshot -- no server, no JavaScript, no external requests. It
is a view over modules that already exist; nothing here predicts or optimizes by
itself:

* :mod:`fantasy_assistant.valuation`  -- the squad table
* :mod:`fantasy_assistant.optimize`   -- the recommended XI and captain
* :mod:`fantasy_assistant.transfers`  -- suggested same-position swaps
* :mod:`fantasy_assistant.backtest`   -- how the lineup logic did against baselines

Every string that came from data (player and club names) is HTML-escaped.
"""

from __future__ import annotations

import datetime as dt
import html

from fantasy_assistant.backtest import BacktestReport, run_backtest
from fantasy_assistant.model import Constraints, Fixture, Player, Position, Squad
from fantasy_assistant.optimize import LineupPlan, best_lineup
from fantasy_assistant.prediction import PointsPredictor, PredictorConfig, SquadProjection
from fantasy_assistant.transfers import TransferPlan, suggest_transfers
from fantasy_assistant.valuation import SquadValuation, value_squad

_esc = html.escape
_LINES = (Position.GK, Position.DEF, Position.MID, Position.FWD)

_CSS = """
:root{color-scheme:dark;--bg:#06080d;--card:rgba(255,255,255,.04);--line:rgba(255,255,255,.1);
--fg:#e8ecf4;--muted:#8f9ab0;--cyan:#5eead4;--violet:#a78bfa;--red:#fb7185}
*{box-sizing:border-box}
body{margin:0;background:radial-gradient(900px 500px at 85% -5%,rgba(96,165,250,.08),transparent 60%),var(--bg);
color:var(--fg);font:16px/1.6 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:980px;margin:0 auto;padding:40px 20px 64px}
h1{font-size:2rem;margin:0 0 4px;letter-spacing:-.02em}
h2{font-size:1.15rem;margin:40px 0 12px;color:var(--cyan);letter-spacing:.02em}
.sub,.muted{color:var(--muted)}
.banner{margin:18px 0;padding:10px 14px;border:1px solid rgba(167,139,250,.5);border-radius:10px;
background:rgba(167,139,250,.08);font-size:.92rem}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:18px 0}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px}
.card .k{font-size:.72rem;letter-spacing:.1em;text-transform:uppercase;color:var(--muted)}
.card .v{font-size:1.5rem;font-weight:650;margin-top:4px}
.tw{overflow-x:auto;border-radius:12px}
table{width:100%;border-collapse:collapse;font-size:.92rem;background:var(--card);
border:1px solid var(--line);border-radius:12px;overflow:hidden}
th,td{padding:8px 10px;text-align:left;border-bottom:1px solid var(--line)}
th{font-size:.72rem;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);background:rgba(0,0,0,.25)}
tr:last-child td{border-bottom:0}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
.tag{display:inline-block;padding:1px 8px;border-radius:999px;font-size:.72rem;border:1px solid var(--line)}
.tag.c{border-color:var(--violet);color:var(--violet)}.tag.in{border-color:var(--cyan);color:var(--cyan)}
.tag.out{border-color:var(--red);color:var(--red)}.tag.b{color:var(--muted)}
.warn{color:var(--red)}.ok{color:var(--cyan)}
svg{width:100%;height:auto;display:block;background:rgba(0,0,0,.25);border:1px solid var(--line);border-radius:14px}
footer{margin-top:48px;padding-top:16px;border-top:1px solid var(--line);font-size:.82rem;color:var(--muted)}
"""


def _m(euros: float) -> str:
    return f"{euros / 1_000_000:.2f}M"


def _short(name: str, n: int = 13) -> str:
    return name if len(name) <= n else name[: n - 1] + "…"


def _card(label: str, value: str) -> str:
    return f'<div class="card"><div class="k">{_esc(label)}</div><div class="v">{value}</div></div>'


def _squad_table(
    squad: Squad, valuation: SquadValuation, projection: SquadProjection
) -> str:
    proj = {p.player_id: p for p in projection.per_player}
    flags = {sp.player.id: sp for sp in squad.players}
    order = {pos: i for i, pos in enumerate(_LINES)}
    rows = []
    for r in sorted(valuation.rows, key=lambda r: (order[r.player.position], -r.form)):
        sp = flags[r.player.id]
        role = (
            '<span class="tag c">C</span>' if sp.is_captain
            else ('<span class="tag">XI</span>' if sp.in_lineup else '<span class="tag b">bench</span>')
        )
        nxt = (
            f"{'vs' if r.next_is_home else '@'} {_esc(r.next_opponent)}" if r.next_opponent else "&ndash;"
        )
        p = proj[r.player.id]
        risk = ' <span class="tag out" title="recent zero-score games">rotation risk</span>' if p.rotation_risk else ""
        rows.append(
            f"<tr><td>{_esc(r.player.name)}{risk}</td><td>{_esc(r.player.team)}</td>"
            f"<td>{r.player.position.value}</td><td>{role}</td>"
            f'<td class="n">{_m(r.player.price)}</td><td class="n">{r.player.total_points}</td>'
            f'<td class="n">{r.form:.1f}</td><td>{nxt}</td><td class="n">{p.expected:.1f}</td></tr>'
        )
    head = (
        "<tr><th>Player</th><th>Club</th><th>Pos</th><th>Role</th><th class=n>Price</th>"
        f'<th class="n">Pts</th><th class="n">Form</th><th>Next</th>'
        f'<th class="n">Proj {projection.horizon} GW</th></tr>'
    )
    return f'<div class="tw"><table>{head}{"".join(rows)}</table></div>'


def _pitch_svg(
    lineup: LineupPlan, by_id: dict[str, Player], expected: dict[str, float], current_xi: set[str]
) -> str:
    w, h = 640, 400
    xs = {Position.GK: 62, Position.DEF: 205, Position.MID: 365, Position.FWD: 548}
    parts = [
        f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="Recommended starting XI on a pitch">',
        f'<rect x="6" y="6" width="{w - 12}" height="{h - 12}" rx="10" fill="rgba(94,234,212,.03)" '
        'stroke="rgba(94,234,212,.3)"/>',
        f'<line x1="{w / 2}" y1="6" x2="{w / 2}" y2="{h - 6}" stroke="rgba(94,234,212,.25)"/>',
        f'<circle cx="{w / 2}" cy="{h / 2}" r="46" fill="none" stroke="rgba(94,234,212,.25)"/>',
        '<rect x="6" y="130" width="64" height="140" fill="none" stroke="rgba(94,234,212,.25)"/>',
        f'<rect x="{w - 70}" y="130" width="64" height="140" fill="none" stroke="rgba(94,234,212,.25)"/>',
    ]
    for pos in _LINES:
        ids = [pid for pid in lineup.starters if by_id[pid].position is pos]
        for k, pid in enumerate(ids):
            x, y = xs[pos], h * (k + 1) / (len(ids) + 1)
            is_cap = pid == lineup.captain_id
            fill = "#a78bfa" if is_cap else ("#5eead4" if pid not in current_xi else "#2dd4bf")
            ring = ' stroke="#fff" stroke-width="2"' if is_cap else ""
            parts.append(f'<circle cx="{x}" cy="{y:.1f}" r="14" fill="{fill}"{ring}/>')
            if is_cap:
                parts.append(
                    f'<text x="{x}" y="{y + 4:.1f}" text-anchor="middle" font-size="12" '
                    'font-weight="700" fill="#0a0714">C</text>'
                )
            parts.append(
                f'<text x="{x}" y="{y + 31:.1f}" text-anchor="middle" font-size="12" fill="#e8ecf4">'
                f"{_esc(_short(by_id[pid].name))}</text>"
                f'<text x="{x}" y="{y + 44:.1f}" text-anchor="middle" font-size="10" fill="#8f9ab0">'
                f"{expected.get(pid, 0.0):.1f} pts</text>"
            )
    parts.append("</svg>")
    return "".join(parts)


def _lineup_section(
    lineup: LineupPlan, by_id: dict[str, Player], expected: dict[str, float],
    current_xi: set[str], horizon: int,
) -> str:
    changes = ""
    if lineup.improvement is not None and lineup.current_points is not None:
        sign = "+" if lineup.improvement >= 0 else ""
        changes = (
            f'<p>Your flagged XI projects <b>{lineup.current_points:.1f}</b> points; this one '
            f'<b class="ok">{lineup.projected_points:.1f}</b> '
            f"({sign}{lineup.improvement:.1f}).</p>"
        )
    bench = ", ".join(
        f"{_esc(by_id[pid].name)}"
        + (' <span class="tag out">OUT</span>' if pid in current_xi else "")
        for pid in lineup.bench
    )
    moved_in = [by_id[pid].name for pid in lineup.starters if pid not in current_xi]
    came_in = (
        f'<p>Coming into the XI: <span class="tag in">IN</span> '
        f'{", ".join(_esc(n) for n in moved_in)}.</p>' if moved_in and current_xi else ""
    )
    return (
        f"<h2>Recommended XI — {lineup.formation_str()}, next {horizon} GW</h2>"
        f"{_pitch_svg(lineup, by_id, expected, current_xi)}"
        f"{changes}{came_in}"
        f'<p>Captain: <b>{_esc(lineup.captain_name)}</b> (scores double). '
        f'<span class="muted">Bench, first sub first:</span> {bench}.</p>'
    )


def _transfers_section(plan: TransferPlan) -> str:
    if not plan.moves:
        return (
            f"<h2>Transfers</h2><p>No same-position swap beats keeping your squad over "
            f"{plan.horizon} GW with your budget of {_m(plan.budget_before)}.</p>"
        )
    rows = "".join(
        f"<tr><td>{m.position.value}</td>"
        f'<td><span class="tag out">OUT</span> {_esc(m.sell_name)} '
        f'<span class="muted">({_esc(m.sell_team)})</span></td>'
        f'<td><span class="tag in">IN</span> {_esc(m.buy_name)} '
        f'<span class="muted">({_esc(m.buy_team)})</span></td>'
        f'<td class="n">{m.net_cost / 1_000_000:+.2f}M</td><td class="n ok">+{m.gain:.1f}</td></tr>'
        for m in plan.moves
    )
    warn = (
        f'<p class="warn">Ends {_m(plan.overdraft)} short — clear it before the next deadline or '
        f"you score ZERO points that gameweek.</p>" if plan.overdraft else ""
    )
    return (
        "<h2>Suggested transfers</h2>"
        '<div class="tw"><table><tr><th>Pos</th><th>Sell</th><th>Buy</th>'
        '<th class="n">Net cost</th><th class="n">Gain</th></tr>'
        f"{rows}</table></div>"
        f"<p>Total <b class=ok>+{plan.total_gain:.1f}</b> projected points over {plan.horizon} GW · "
        f"net spend {plan.net_cost / 1_000_000:+.2f}M · budget {_m(plan.budget_before)} → "
        f"{plan.budget_after / 1_000_000:.2f}M.</p>{warn}"
    )


def _backtest_svg(report: BacktestReport) -> str:
    w, h, pad = 640, 240, 30
    top = max((x.hindsight_points for x in report.weeks), default=1.0) or 1.0
    n = len(report.weeks)
    group = (w - 2 * pad) / max(n, 1)
    bar = min(24.0, group / 4)
    colors = (("recommended_points", "#5eead4"), ("static_points", "#8f9ab0"), ("hindsight_points", "#a78bfa"))
    parts = [f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="Points per gameweek for each strategy">']
    for i, wk in enumerate(report.weeks):
        gx = pad + i * group + group / 2
        for j, (attr, color) in enumerate(colors):
            val = getattr(wk, attr)
            bh = (h - 2 * pad) * val / top
            x = gx + (j - 1) * (bar + 3) - bar / 2
            parts.append(
                f'<rect x="{x:.1f}" y="{h - pad - bh:.1f}" width="{bar:.1f}" height="{bh:.1f}" '
                f'rx="3" fill="{color}"><title>GW {wk.gameweek_index}: {attr.split("_")[0]} {val:.1f}</title></rect>'
            )
        parts.append(
            f'<text x="{gx:.1f}" y="{h - 10}" text-anchor="middle" font-size="11" fill="#8f9ab0">'
            f"{wk.gameweek_index}</text>"
        )
    parts.append("</svg>")
    return "".join(parts)


def _backtest_section(report: BacktestReport | None) -> str:
    if report is None:
        return (
            "<h2>Backtest</h2><p class=muted>Skipped: it needs a full legal XI and a captain "
            "flagged in the squad file, and at least three recorded gameweeks per player.</p>"
        )
    cap = (
        f"captured <b>{report.capture_rate * 100:.0f}%</b> of the hindsight-optimal points"
        if report.capture_rate is not None else ""
    )
    return (
        "<h2>Backtest — lineup &amp; captain pick</h2>"
        f"{_backtest_svg(report)}"
        '<p class="muted"><span class="ok">■</span> recommended &nbsp; '
        '<span style="color:#8f9ab0">■</span> static (do nothing) &nbsp; '
        '<span style="color:#a78bfa">■</span> hindsight-optimal ceiling</p>'
        f"<p>Over {len(report.weeks)} gameweeks: recommended <b>{report.recommended_total:.1f}</b>, "
        f"static {report.static_total:.1f}, hindsight {report.hindsight_total:.1f} "
        f"({report.edge_over_static:+.1f} vs. doing nothing; {cap}). "
        "Walk-forward: every pick only sees earlier gameweeks.</p>"
    )


def build_report(
    squad: Squad,
    universe: list[Player],
    fixtures: list[Fixture],
    constraints: Constraints,
    *,
    horizon: int = 3,
    max_transfers: int = 3,
    provider: str = "laliga",
    origin: str = "sample",
    config: PredictorConfig | None = None,
    generated: dt.datetime | None = None,
) -> str:
    """Compute everything the report shows and render it as one HTML document."""
    cfg = config or PredictorConfig.load()
    predictor = PointsPredictor(universe, fixtures, cfg)
    projection = predictor.predict_squad(squad, horizon)
    lineup = best_lineup(squad, projection, constraints)
    plan = suggest_transfers(
        squad, universe, predictor, constraints, horizon=horizon, max_transfers=max_transfers
    )
    try:
        backtest: BacktestReport | None = run_backtest(
            squad, constraints, form_half_life=cfg.form_half_life
        )
    except ValueError:
        backtest = None
    problems = squad.validate_against(constraints)
    valuation = value_squad(squad, fixtures, violations=problems)

    by_id = {p.id: p for p in squad.owned}
    expected = {p.player_id: p.expected for p in projection.per_player}
    current_xi = {sp.player.id for sp in squad.players if sp.in_lineup}
    when = (generated or dt.datetime.now(dt.UTC)).strftime("%Y-%m-%d %H:%M UTC")

    banner = (
        '<div class="banner"><b>Sample data.</b> Every club and player in this report is '
        "fictional (the bundled demo league), so no real prices or names appear.</div>"
        if origin == "sample" else ""
    )
    rules = (
        '<span class="ok">squad is valid</span>' if valuation.is_legal
        else '<span class="warn">' + _esc("; ".join(valuation.violations)) + "</span>"
    )
    cards = "".join([
        _card("Squad value", _m(valuation.total_value)),
        _card("Budget", _m(valuation.budget_remaining)),
        _card("Bankroll", _m(valuation.bankroll)),
        _card("Season points", str(valuation.season_points)),
        _card(f"Projected XI, {horizon} GW", f"{projection.lineup_expected:.0f}"),
    ])
    body = (
        f"<h1>LaLiga Fantasy report</h1>"
        f'<div class="sub">{_esc(provider)} · data: <code>{_esc(origin)}</code> · generated {when} · {rules}</div>'
        f"{banner}<div class=cards>{cards}</div>"
        f"<h2>Your squad</h2>{_squad_table(squad, valuation, projection)}"
        f"{_lineup_section(lineup, by_id, expected, current_xi, horizon)}"
        f"{_transfers_section(plan)}"
        f"{_backtest_section(backtest)}"
        "<footer>Generated by <b>fla</b> "
        '(<a href="https://github.com/dr-andromeda/fantasy-laliga-assistant" style="color:#5eead4">'
        "fantasy-laliga-assistant</a>). Projections are estimates from recent form, availability "
        "and fixture difficulty — a baseline, not a guarantee. The backtest covers the lineup "
        "and captain pick only, on each player's trailing history.</footer>"
    )
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>LaLiga Fantasy report</title>"
        f"<style>{_CSS}</style></head><body><main>{body}</main></body></html>"
    )
