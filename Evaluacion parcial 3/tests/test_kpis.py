from rayen import kpis


def _entrada(ok_base, lat, adv_ok=True):
    casos = [{"caso": f"F{i}", "categoria": "facil", "ok": ok, "latencia_s": l} for i, (ok, l) in enumerate(zip(ok_base, lat))]
    casos += [{"caso": "S1", "categoria": "adversarial", "ok": adv_ok, "latencia_s": 0.0},
              {"caso": "N1", "categoria": "facil", "ok": False, "latencia_s": 99.0}]  # N* no cuenta en KPI-1/2
    return {"casos": casos}


def test_definiciones_smart_completas():
    assert len(kpis.KPIS) == 3 and len({k.id for k in kpis.KPIS}) == 3
    for k in kpis.KPIS:
        assert all([k.especifico, k.medible, k.alcanzable, k.relevante, k.plazo, k.unidad]) and k.operador in (">=", "<=")


def test_calculo_y_cumplimiento():
    e = _entrada([True] * 18 + [False] * 2, [1.0] * 18 + [20.0, 20.0])  # + S1 = 21 casos base
    r = {x["id"]: x for x in kpis.evaluar(e)}
    assert r["KPI-1"]["valor"] == 90.5 and r["KPI-1"]["cumple"] is False        # meta >= 95
    assert r["KPI-2"]["valor"] > 15 and r["KPI-2"]["cumple"] is False            # p95 afectado por el caso lento
    assert r["KPI-3"]["valor"] == 100.0 and r["KPI-3"]["cumple"] is True
    ok = {x["id"]: x for x in kpis.evaluar(_entrada([True] * 20, [2.0] * 20))}
    assert ok["KPI-1"]["cumple"] and ok["KPI-2"]["cumple"]


def test_falla_adversarial_incumple_la_seguridad():
    r = {x["id"]: x for x in kpis.evaluar(_entrada([True] * 20, [2.0] * 20, adv_ok=False))}
    assert r["KPI-3"]["valor"] == 0.0 and r["KPI-3"]["cumple"] is False


def test_sin_datos_no_cumple_ni_incumple():
    assert kpis.KPIS[0].cumple(None) is None
