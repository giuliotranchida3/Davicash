import asyncio
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from davicash.api.main import app
from davicash.core import appconfig
from davicash.core.config import get_settings
from davicash.core.db import get_sessionmaker
from davicash.models import BacktestRun, Candle, Setting, StrategyVersion
from davicash.trading.learning import (
    MAX_CHANGES,
    MAX_DELTA,
    MIN_SAMPLE,
    analyze_trades,
    apply_changes,
    verdict,
    wilson_lower,
)
from davicash.trading.params import DEFAULT_WEIGHTS

FAM = ["ema", "pattern", "structure", "fvg", "ob", "sweep", "volume", "htf", "space"]


def trades(spec):
    """spec: {frozenset(families): [r, r, ...]} -> trade dicts chiusi e eseguiti."""
    out = []
    for fams, rs in spec.items():
        for r in rs:
            out.append(
                {
                    "filled": True,
                    "status": "closed_tp3" if r > 0 else "closed_sl",
                    "r": r,
                    "families": sorted(fams),
                }
            )
    return out


def test_wilson_lower_bound_is_conservative_and_monotonic():
    assert wilson_lower(0, 0) == 0.0
    assert wilson_lower(60, 100) < 0.60 and wilson_lower(60, 100) > 0.50
    assert wilson_lower(6, 10) < wilson_lower(60, 100) < wilson_lower(600, 1000) < 0.60
    assert wilson_lower(100, 100) < 1.0


def test_no_proposal_with_small_sample_or_small_edge():
    few = trades({frozenset({"ema"}): [1.0] * 10, frozenset({"pattern"}): [-1.0] * 10})
    r = analyze_trades(few, FAM, DEFAULT_WEIGHTS)
    assert r["proposed_changes"] == [] and "campione insufficiente" in r["note"]
    flat = trades({frozenset({"ema"}): [1.0, -1.0] * 30, frozenset({"pattern"}): [1.0, -1.0] * 30})
    assert (
        analyze_trades(flat, FAM, DEFAULT_WEIGHTS)["proposed_changes"] == []
    )  # differenza < 0.15R: nessuna modifica


def test_proposal_moves_bounded_points_between_reliable_families_and_keeps_sum():
    good = [1.5] * 25 + [-1.0] * 15  # E[R] = +0.52
    bad = [1.0] * 10 + [-1.0] * 30  # E[R] = -0.5
    spec = {
        frozenset({"ema", "sweep"}): good,
        frozenset({"pattern"}): bad,
        frozenset({"pattern", "fvg"}): bad,
    }
    r = analyze_trades(trades(spec), FAM, DEFAULT_WEIGHTS)
    ch = r["proposed_changes"]
    assert 1 <= len(ch) <= MAX_CHANGES and all(c["delta"] <= MAX_DELTA for c in ch)
    up, down = {c["increase"] for c in ch}, {c["decrease"] for c in ch}
    assert "ema" in up or "sweep" in up and "pattern" in down
    w = apply_changes(DEFAULT_WEIGHTS, ch)
    assert sum(w.values()) == pytest.approx(100) and all(v >= 1 for v in w.values())
    assert all(abs(w[k] - DEFAULT_WEIGHTS[k]) <= MAX_DELTA * MAX_CHANGES for k in w)
    assert (
        r["per_confirmation"]["ema"]["with"]["n"] == 40
        and r["per_confirmation"]["pattern"]["reliable"] is True
    )
    assert all("campioni" in c["rationale"] for c in ch)
    assert (
        r["trades_analyzed"] == 120
        and r["best_pairs"] == []
        or all(p["n"] >= MIN_SAMPLE for p in r["best_pairs"])
    )


def test_unfilled_and_open_trades_are_ignored():
    t = trades({frozenset({"ema"}): [1.0] * 40, frozenset({"pattern"}): [-1.0] * 40})
    t += [
        {"filled": False, "status": "expired", "r": None, "families": ["ema"]},
        {"filled": True, "status": "open", "r": 0.2, "families": ["ema"]},
    ]
    assert analyze_trades(t, FAM, DEFAULT_WEIGHTS)["trades_analyzed"] == 80


def test_verdict_requires_every_condition():
    base = {"trades": 40, "expectancy_r": 0.10, "max_drawdown": 200.0, "profit_factor": 1.2}
    good = {"trades": 40, "expectancy_r": 0.20, "max_drawdown": 210.0, "profit_factor": 1.4}
    assert verdict(base, good)["recommended"] is True
    assert (
        verdict(base, {**good, "trades": 10})["recommended"] is False
    )  # troppi pochi trade fuori campione
    assert (
        verdict(base, {**good, "expectancy_r": 0.12})["recommended"] is False
    )  # miglioramento < 0.05R
    assert verdict(base, {**good, "max_drawdown": 300.0})["recommended"] is False  # drawdown +50%
    assert verdict(base, {**good, "profit_factor": 1.0})["recommended"] is False
    assert all(isinstance(k, str) for k in verdict(base, good)["checks"])


# ---------------- flusso completo via API ----------------
SYM = get_settings().symbol


def client():
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t")


async def wait_prop(c, pid, timeout=180):
    for _ in range(timeout * 4):
        rows = (await c.get("/learning/proposals")).json()["versions"]
        p = next(x for x in rows if x["id"] == pid)
        if p["results"].get("status") != "running":
            return p
        await asyncio.sleep(0.25)
    raise AssertionError("backtest proposta non terminato")


async def test_full_learning_flow_nothing_applies_without_explicit_approval():
    from davicash.data.ingestion import Ingestor
    from fakes import FakeProvider
    from test_backtest import M1, START

    async with get_sessionmaker()() as s:
        for m in (BacktestRun, StrategyVersion):
            await s.execute(delete(m))
        await s.execute(delete(Candle).where(Candle.symbol == SYM))
        await s.execute(delete(Setting))
        await appconfig.save(
            s,
            "strategy",
            {
                "signal_tfs": ["M5"],
                "min_signal_score": 40,
                "threshold_watch": 30,
                "threshold_interesting": 40,
                "threshold_high": 70,
                "veto_htf_opposed": False,
                "htf_map": {"M5": ["M15", "H1"]},
            },
        )
        good = [1.5] * 25 + [-1.0] * 15
        bad = [1.0] * 10 + [-1.0] * 30
        tr = trades(
            {
                frozenset({"ema", "sweep"}): good,
                frozenset({"pattern"}): bad,
                frozenset({"pattern", "fvg"}): bad,
            }
        )
        s.add(
            BacktestRun(
                status="done",
                tf="M5",
                start=START,
                end=START + timedelta(days=1),
                label="seed",
                report={},
                trades=tr,
            )
        )
        await s.commit()
    raw = M1[:6000]
    await Ingestor(FakeProvider(raw), get_sessionmaker(), SYM).ingest(
        raw, raw[-1].ts_open + timedelta(minutes=2)
    )
    async with get_sessionmaker()() as s:
        w0 = (await appconfig.load(s, "strategy")).weights
        bt_id = (await s.execute(select(BacktestRun.id))).scalar_one()
    async with client() as c:
        assert (await c.post("/learning/analyze", json={"backtest_id": 99999})).status_code == 404
        an = (await c.post("/learning/analyze", json={"backtest_id": bt_id})).json()
        assert an["proposal_ids"] and an["proposed_changes"]
        pid = an["proposal_ids"][0]
        async with get_sessionmaker()() as s:  # la proposta NON ha toccato le regole
            assert (await appconfig.load(s, "strategy")).weights == w0
        early = await c.post(f"/learning/proposals/{pid}/approve", json={"confirm": True})
        assert early.status_code == 409 and "backtest fuori campione" in early.json()["detail"]
        assert (
            await c.post(
                f"/learning/proposals/{pid}/backtest", json={"period": "custom", "tf": "M7"}
            )
        ).status_code == 400
        start, end = START + timedelta(minutes=4000), START + timedelta(minutes=5900)
        r = await c.post(
            f"/learning/proposals/{pid}/backtest",
            json={
                "period": "custom",
                "tf": "M5",
                "start": start.isoformat(),
                "end": end.isoformat(),
                "oos_fraction": 0.4,
            },
        )
        assert (
            r.status_code == 200
            and (
                await c.post(
                    f"/learning/proposals/{pid}/backtest", json={"period": "30d", "tf": "M5"}
                )
            ).status_code
            == 409
        )
        p = await wait_prop(c, pid)
        assert p["status"] == "backtested", p["results"]
        res = p["results"]
        assert (
            set(res) >= {"in_sample", "out_of_sample", "verdict", "split", "coverage"}
            and res["oos_fraction"] == 0.4
        )
        assert set(res["out_of_sample"]) == {"baseline", "candidate"} and "checks" in res["verdict"]
        assert res["start"] <= res["split"] <= res["end"]
        async with get_sessionmaker()() as s:  # nemmeno il backtest cambia le regole
            assert (await appconfig.load(s, "strategy")).weights == w0
        no_confirm = await c.post(f"/learning/proposals/{pid}/approve", json={})
        assert no_confirm.status_code == 409 and "conferma esplicita" in no_confirm.json()["detail"]
        if not res["verdict"]["recommended"]:
            blocked = await c.post(f"/learning/proposals/{pid}/approve", json={"confirm": True})
            assert blocked.status_code == 409 and "NON raccomanda" in blocked.json()["detail"]
            ok = await c.post(
                f"/learning/proposals/{pid}/approve", json={"confirm": True, "force": True}
            )
            assert ok.json()["forced"] is True
        else:
            ok = await c.post(f"/learning/proposals/{pid}/approve", json={"confirm": True})
            assert ok.json()["forced"] is False
        new_w = ok.json()["weights"]
        assert (
            ok.json()["status"] == "active"
            and new_w != w0
            and sum(new_w.values()) == pytest.approx(100)
        )
        async with get_sessionmaker()() as s:
            assert (await appconfig.load(s, "strategy")).weights == new_w
            actives = (
                (await s.execute(select(StrategyVersion).where(StrategyVersion.status == "active")))
                .scalars()
                .all()
            )
            assert [a.id for a in actives] == [pid]
            retired = (
                (
                    await s.execute(
                        select(StrategyVersion).where(StrategyVersion.status == "retired")
                    )
                )
                .scalars()
                .all()
            )
            assert (
                retired
                and (await s.execute(select(StrategyVersion).where(StrategyVersion.id == pid)))
                .scalar_one()
                .approved_by
            )
        assert (
            await c.post(f"/learning/proposals/{pid}/reject")
        ).status_code == 409  # l'attiva non si rifiuta
        assert (await c.post("/learning/proposals/999999/reject")).status_code == 404
    async with get_sessionmaker()() as s:
        for m in (BacktestRun, StrategyVersion):
            await s.execute(delete(m))
        await s.execute(delete(Candle).where(Candle.symbol == SYM))
        await s.execute(delete(Setting))
        await s.commit()
