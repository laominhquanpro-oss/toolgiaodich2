# -*- coding: utf-8 -*-
"""
Client REST futures MEXC (base api.mexc.com — theo tài liệu chính thức 2025+).

Cách ký (PRIVATE):
  - Header: ApiKey, Request-Time (ms), Signature, Content-Type: application/json
  - POST : payload = JSON string của params (không sort)  -> auth = key + ts + payload
  - GET  : payload = params sort theo alphabet, ghép k=v bằng &  -> auth = key + ts + payload
  - Signature = HMAC-SHA256(auth, secret_key) dạng hex.
"""
import hashlib
import hmac
import json
import time
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
from urllib.parse import quote

import requests

BASE = "https://api.mexc.com"
PUB = BASE + "/api/v1/contract"
PRV = BASE + "/api/v1/private"


class ApiError(Exception):
    def __init__(self, code, message):
        super().__init__(f"MEXC API [{code}] {message}")
        self.code = code
        self.message = message


def _enc(v):
    # encodeURIComponent-style (khớp ccxt)
    return quote(str(v), safe="~!*'()")


class MexcClient:
    def __init__(self, api_key="", api_secret="", timeout=12):
        self.key = api_key
        self.secret = api_secret
        self.timeout = timeout
        self._contracts = None
        self._contracts_ts = 0.0
        self._sess = requests.Session()
        self._sess.headers.update({"User-Agent": "mexc-turbo/1.0"})

    # ---------------- PUBLIC ----------------
    def _public_get(self, path, params=None):
        url = PUB + path
        if params:
            url += "?" + "&".join(f"{k}={_enc(v)}" for k, v in params.items())
        r = self._sess.get(url, timeout=self.timeout)
        r.raise_for_status()
        js = r.json()
        if not js.get("success", False):
            raise ApiError(js.get("code", -1), js.get("message", "public error"))
        return js.get("data")

    def get_klines(self, symbol, interval="Min5", limit=150):
        """GET /api/v1/contract/kline/{symbol} -> dict {time,open,close,high,low,vol,...}"""
        return self._public_get(f"/kline/{symbol}", {"interval": interval})

    def get_funding_rate(self, symbol):
        """Funding hiện tại (công khai, không cần API key).

        Trả dict {funding_rate, next_settle_ms, collect_cycle_h} hoặc None nếu lỗi.
        funding_rate dương: LONG trả SHORT mỗi chu kỳ (mặc định 8h)."""
        try:
            d = self._public_get(f"/funding_rate/{symbol}") or {}
            return {"funding_rate": float(d.get("fundingRate", 0.0)),
                    "next_settle_ms": int(d.get("nextSettleTime", 0)),
                    "collect_cycle_h": float(d.get("collectCycle", 8))}
        except Exception:
            return None

    def get_contracts(self, force=False):
        now = time.time()
        if not force and self._contracts and now - self._contracts_ts < 3600:
            return self._contracts
        data = self._public_get("/detail") or []
        self._contracts = {c["symbol"]: c for c in data if c.get("symbol")}
        self._contracts_ts = now
        return self._contracts

    def contract(self, symbol):
        c = self.get_contracts().get(symbol)
        if c is None:
            raise ApiError(404, f"Không tìm thấy contract {symbol}")
        return c

    # ---------------- PRIVATE ----------------
    def _signed(self, method, path, params=None):
        if not self.key or not self.secret:
            raise ApiError(-1, "Chưa cấu hình MEXC_API_KEY / MEXC_API_SECRET")
        params = {k: v for k, v in (params or {}).items() if v is not None}
        ts = str(int(time.time() * 1000))
        if method == "GET":
            payload = "&".join(f"{k}={_enc(v)}" for k, v in sorted(params.items()))
            url = PRV + path + (f"?{payload}" if payload else "")
            body = None
        else:
            payload = json.dumps(params, separators=(",", ":"), ensure_ascii=False)
            url = PRV + path
            body = payload.encode("utf-8")
        auth = self.key + ts + payload
        sig = hmac.new(self.secret.encode(), auth.encode(), hashlib.sha256).hexdigest()
        headers = {
            "ApiKey": self.key,
            "Request-Time": ts,
            "Signature": sig,
            "Content-Type": "application/json",
        }
        r = self._sess.request(method, url, headers=headers, data=body, timeout=self.timeout)
        js = r.json()
        if not js.get("success", False):
            raise ApiError(js.get("code", r.status_code), js.get("message", "private error"))
        return js.get("data")

    # ---- tài khoản / vị thế ----
    def get_assets(self):
        """GET /private/account/assets -> list {currency, availableBalance, equity, unrealized, ...}"""
        return self._signed("GET", "/account/assets") or []

    def balance_usdt(self):
        for a in self.get_assets():
            if a.get("currency") == "USDT":
                return {
                    "available": float(a.get("availableBalance") or 0),
                    "equity": float(a.get("equity") or a.get("cashBalance") or 0),
                    "unrealized": float(a.get("unrealized") or 0),
                }
        return {"available": 0.0, "equity": 0.0, "unrealized": 0.0}

    def get_positions(self, symbol=None):
        """GET /private/position/open_positions -> list vị thế đang giữ (state=1)."""
        p = {"symbol": symbol} if symbol else None
        data = self._signed("GET", "/position/open_positions", p)
        return [x for x in (data or []) if x.get("state") == 1 and float(x.get("holdVol") or 0) > 0]

    def get_position_mode(self):
        """Trả về 1 (hedge) / 2 (oneway) / None nếu không biết."""
        try:
            data = self._signed("GET", "/position/position_mode")
        except Exception:
            return None
        if isinstance(data, dict):
            v = data.get("positionMode", data.get("data"))
            try:
                return int(v)
            except (TypeError, ValueError):
                return None
        try:
            return int(data)
        except (TypeError, ValueError):
            return None

    # ---- đặt lệnh ----
    def create_order(self, req):
        """POST /private/order/create"""
        return self._signed("POST", "/order/create", req)

    def place_plan(self, req):
        """POST /private/planorder/place/v2 (lệnh kích hoạt: TP/SL dự phòng)"""
        return self._signed("POST", "/planorder/place/v2", req)

    def cancel_plan_all(self, symbol):
        return self._signed("POST", "/planorder/cancel_all", {"symbol": symbol})

    def close_all_positions(self):
        return self._signed("POST", "/position/close_all", {})

    def set_leverage(self, symbol, leverage, open_type, position_type):
        return self._signed(
            "POST",
            "/position/change_leverage",
            {"symbol": symbol, "leverage": leverage,
             "openType": open_type, "positionType": position_type},
        )

    # ---------------- làm tròn theo quy tắc contract ----------------
    @staticmethod
    def _unit_decimals(unit):
        return max(0, -Decimal(str(unit)).as_tuple().exponent)

    def round_price(self, symbol, price):
        c = self.contract(symbol)
        unit = Decimal(str(c.get("priceUnit") or Decimal(10) ** (-int(c.get("priceScale") or 0))))
        if unit <= 0:
            unit = Decimal(1)
        steps = (Decimal(str(price)) / unit).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        return float(steps * unit)

    def round_vol(self, symbol, vol):
        """Làm tròn xuống theo volScale (số hợp đồng)."""
        c = self.contract(symbol)
        scale = int(c.get("volScale") or 0)
        q = Decimal(str(vol)).quantize(Decimal(1).scaleb(-scale), rounding=ROUND_DOWN)
        return float(q)

    def min_vol(self, symbol):
        return float(self.contract(symbol).get("minVol") or 1)

    def contract_size(self, symbol):
        return float(self.contract(symbol).get("contractSize") or 1)
