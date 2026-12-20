# -*- coding: utf-8 -*-
"""
MEXC TURBO v4 — Kiến trúc ĐA KHUNG (multi-timeframe) + CHẤM ĐIỂM vào lệnh.

Nguyên tắc theo yêu cầu vận hành:
  • Khung ĐÁNH CHÍNH: M1 / M3 / M5 — nơi chiến lược bắn tín hiệu và vào lệnh.
  • Khung BỔ TRỢ: M15 / M60 / H4 — chỉ làm "bias" xu hướng lớn, không tự vào lệnh.
  • Mọi chiến lược kết hợp thành ĐIỂM VÀO LỆNH 0–100 cho từng hướng:
        Điểm = 55% × điểm chiến lược (TB 3 họ mạnh nhất, gộp 3 khung đánh)
             + 15% × độ rộng đồng thuận (số họ cùng hướng)
             + 20% × bias khung lớn (H4 40% + M60 35% + M15 25%)
             + 10% × sức mạnh regime khung M5
    Chỉ vào lệnh khi Điểm ≥ SCORE_THRESHOLD (mặc định 70), bias khung lớn không
    chống mạnh (bias ngược < 30), và khoảng SL đủ xa để thắng phí
    (≥ MIN_SL_BPS điểm cơ bản của giá — chống chết phí ở khung M1).
  • SL/TP neo theo ATR của M5 (ổn định hơn M1), ép RR ≥ MIN_RR.
"""
import strategy as S
import strategies_lib as LIB

TF_MIN = {"Min1": 1, "Min3": 3, "Min5": 5, "Min15": 15, "Min60": 60, "Hour4": 240}
EXEC_TFS = ["Min1", "Min3", "Min5"]
BIAS_TFS = [("Hour4", 0.40), ("Min60", 0.35), ("Min15", 0.25)]
EXEC_WEIGHT = {"Min5": 0.5, "Min3": 0.3, "Min1": 0.2}
SIGNAL_TTL_MIN = {"Min1": 2, "Min3": 6, "Min5": 10}   # tín hiệu còn hiệu lực (phút)


def aggregate(times, candles, tf_min):
    """Gộp nến M1 thành khung tf_min phút (canh theo mốc UTC)."""
    out_t, out_c = [], []
    bucket = None
    cur = None
    for t, (o, h, l, c, v) in zip(times, candles):
        b = (t // (tf_min * 60)) * (tf_min * 60)
        if b != bucket:
            if cur is not None:
                out_t.append(bucket); out_c.append(tuple(cur))
            bucket = b
            cur = [o, h, l, c, v]
        else:
            cur[1] = max(cur[1], h); cur[2] = min(cur[2], l); cur[3] = c; cur[4] += v
    if cur is not None:
        out_t.append(bucket); out_c.append(tuple(cur))
    return out_t, out_c


def tf_ctx(times, candles, cfg, client, symbol="BT"):
    o = [x[0] for x in candles]; h = [x[1] for x in candles]
    l = [x[2] for x in candles]; c = [x[3] for x in candles]; v = [x[4] for x in candles]
    ind = S.build_indicators(o, h, l, c, v)
    return {"o": o, "c": c, "h": h, "l": l, "v": v, "times": times, "ind": ind,
            "client": client, "cfg": cfg, "symbol": symbol}


def regime_at(ctx, i):
    return S.detect_regime(ctx["ind"], i)


def bias_from_regimes(regimes):
    """regimes: {tf: regime_dict} -> bias -100..+100 (dương = thiên tăng)."""
    total = 0.0
    parts = {}
    for tf, w in BIAS_TFS:
        rg = regimes.get(tf)
        if not rg or rg["name"] in ("VOLATILE", "UNKNOWN"):
            parts[tf] = 0.0
            continue
        sign = 1 if rg["name"] == "TREND_UP" else (-1 if rg["name"] == "TREND_DOWN" else 0)
        parts[tf] = sign * rg["strength"] * w
        total += parts[tf]
    return round(total, 1), parts


def evaluate_tf(ctx, i, names):
    """Chạy chiến lược tại nến i của một khung -> list (name, family, dir, sl_m, tp_m, score)."""
    regime = regime_at(ctx, i)
    if regime["name"] in ("VOLATILE", "UNKNOWN"):
        return [], regime
    c = dict(ctx)
    c["i"] = i
    c["regime"] = regime
    fired = []
    for name in names:
        meta = LIB.REGISTRY[name]
        if regime["name"] not in meta["regimes"]:
            continue
        try:
            d, sl_m, tp_m, _diag, score = meta["fn"](c)
        except Exception:
            continue
        if d:
            fired.append((name, meta["family"], d, sl_m, tp_m, float(score)))
    return fired, regime


def score_direction(fired_by_tf, bias, m5_regime):
    """
    fired_by_tf: {tf: [(name, family, dir, sl_m, tp_m, score), ...]} (tín hiệu còn hiệu lực)
    Trả về {direction: {score, strat, breadth, bias_c, regime_c, families, sl_mult, tp_mult, names}}
    """
    out = {}
    for direction in ("long", "short"):
        fam_scores = {}
        fam_levels = {}
        names = []
        for tf, fired in fired_by_tf.items():
            w = EXEC_WEIGHT.get(tf, 0.2)
            for name, family, d, sl_m, tp_m, s in fired:
                if d != direction:
                    continue
                names.append(f"{name}@{tf}")
                cur = fam_scores.get(family)
                val = s * (0.7 + 0.3 * w * 2)   # khung lớn hơn trong nhóm đánh được trọng số cao hơn
                if cur is None or val > cur:
                    fam_scores[family] = val
                    fam_levels[family] = (sl_m, tp_m, s)
        if not fam_scores:
            continue
        top = sorted(fam_scores.values(), reverse=True)[:3]
        strat = sum(top) / len(top)
        breadth = min(100.0, len(fam_scores) * 25.0)
        bias_d = bias if direction == "long" else -bias
        bias_c = max(0.0, min(100.0, bias_d))
        if m5_regime and m5_regime.get("direction") == direction:
            regime_c = float(m5_regime["strength"])
        elif m5_regime and m5_regime["name"] == "RANGE":
            regime_c = 40.0
        else:
            regime_c = 15.0
        total = 0.55 * strat + 0.15 * breadth + 0.20 * bias_c + 0.10 * regime_c
        sl_mult = max(v[0] for v in fam_levels.values())
        tot_w = sum(v[2] for v in fam_levels.values()) or 1.0
        tp_mult = sum(v[1] * v[2] for v in fam_levels.values()) / tot_w
        out[direction] = {
            "score": round(total, 1), "strat": round(strat, 1), "breadth": breadth,
            "bias_c": round(bias_c, 1), "regime_c": regime_c,
            "families": sorted(fam_scores), "names": names,
            "fam_scores": {k: round(v, 1) for k, v in sorted(fam_scores.items())},
            "sl_mult": sl_mult, "tp_mult": tp_mult,
            "bias_oppose": round(max(0.0, -bias_d), 1),
        }
    return out


def entry_ok(scored_dir, cfg, entry_price, sl_price, direction=None, m60_dir=None, htf_fams=None):
    """
    Điều kiện vào lệnh: điểm ≥ ngưỡng, xác nhận khung lớn, SL đủ xa thắng phí.
    HTF_CONFIRM:
      - "m60" (mặc định): M60 không được ngược xu hướng với lệnh (backtest v4.1 tốt nhất).
      - "bias": bias khung lớn không được ngược chiều lệnh.
      - "family": cần ≥1 họ chiến lược khung lớn (M15/M60) đồng hướng.
      - "off": chỉ chặn bias chống mạnh (≥30).
    """
    if scored_dir["score"] < cfg.score_threshold:
        return False, f"điểm {scored_dir['score']} < {cfg.score_threshold}"
    mode = getattr(cfg, "htf_confirm", "m60")
    if mode == "m60" and direction and m60_dir not in (None, direction):
        return False, f"M60 đang ngược xu hướng ({m60_dir})"
    if mode == "bias" and scored_dir["bias_oppose"] > 0:
        return False, f"bias khung lớn ngược chiều {scored_dir['bias_oppose']}"
    if mode == "family" and direction and not (htf_fams or {}).get(direction):
        return False, "chưa có họ chiến lược khung lớn đồng hướng"
    if scored_dir["bias_oppose"] >= 30:
        return False, f"bias khung lớn chống {scored_dir['bias_oppose']}"
    dist_bps = abs(entry_price - sl_price) / entry_price * 10000
    if dist_bps < cfg.min_sl_bps:
        return False, f"SL chỉ {dist_bps:.1f}bps < {cfg.min_sl_bps}bps (phí ăn hết)"
    return True, "đủ điều kiện"
