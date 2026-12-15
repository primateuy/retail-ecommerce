# -*- coding: utf-8 -*-
"""
Simulador de ITD (Fiserv) para tests y demo, sin red ni terminal (tarea 3732).

Reemplaza ``requests.post``: responde según el endpoint con un guion de respuestas y
registra cada request (endpoint + JSON) para poder afirmar sobre el payload exacto.

Guiones (``scenario``):
- ``aprobado``: compra RC 0 → Query 10 → Query 12 (tarjeta leída) → confirm 0 → Query final RC 0 / PosResponseCode 00.
- ``sin_lectura``: compra RC 0 → Query 10 hasta que RemainingExpirationTime llega a 0 (nunca se pasa la tarjeta).
- ``leida_y_vence``: compra RC 0 → Query 12 → confirm 0 → Query 12 con RemainingExpirationTime 0 (pinpad colgado tras confirmar).
- ``confirm_999``: compra RC 0 → Query 12 → confirm 999 → Query final RC 0 (ITD confirmó con los datos originales).
- ``leida_rt0_aprueba``: Query 12 con RemainingExpirationTime 0 al leer y después la aprobación (no hay que reversar).
- ``red_tras_lectura``: Query 12 y después la consulta falla siempre por red.
- ``red_un_corte``: un error de red aislado en la consulta y después el flujo aprobado.
- ``itd_999_tras_lectura``: Query 12 y después ITD responde 999 (JSON) siempre.
- ``rc10_rt0_tras_lectura``: Query 12, después 10 con RemainingExpirationTime 0 y después la aprobación.
- ``sin_rt``: Query 10 sin RemainingExpirationTime, para siempre (sólo corta el límite de consultas).
- ``pin_ct``: compra RC 0 → Query 12 → confirm 0 → Query final RC 0 / PosResponseCode CT / ext 10 (caso staging 09/12).
"""
import itertools
import json

_TX_IDS = itertools.count(27000)


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status
        self.text = json.dumps(payload)

    def json(self):
        return dict(self._payload)


def _card(amount, currency):
    return {
        'Acquirer': 8, 'Issuer': 34, 'CardNumber': '430307', 'InputMode': 'L',
        'Currency': currency, 'TotalAmount': amount, 'Plan': '00', 'Quota': '00',
    }


class FakeITD:
    """Callable con la firma de ``requests.post``."""

    def __init__(self, scenario='aprobado', cancel_rc=0, reverse_rc=0):
        self.scenario = scenario
        self.cancel_rc = cancel_rc
        self.reverse_rc = reverse_rc
        self.calls = []          # [(endpoint_suffix, payload_dict)]
        self._queries = 0
        self._tx = None

    # utilidades de aserción
    def payloads(self, suffix):
        return [p for (e, p) in self.calls if e == suffix]

    def endpoints(self):
        return [e for (e, _p) in self.calls]

    def __call__(self, url, json=None, headers=None, timeout=None, **kw):
        suffix = '/' + url.rstrip('/').rsplit('/', 1)[-1]
        self.calls.append((suffix, dict(json or {})))
        data = json or {}
        if suffix == '/processFinancialPurchase':
            self._tx = str(next(_TX_IDS))
            self._purchase = dict(data)
            return FakeResponse({'ResponseCode': 0, 'TransactionId': int(self._tx), 'STransactionId': self._tx})
        if suffix == '/processConfirmFinancialPurchase':
            if self.scenario == 'confirm_999':
                return FakeResponse({'ResponseCode': 999})
            return FakeResponse({'ResponseCode': 0})
        if suffix == '/cancelFinancialPurchase':
            return FakeResponse({'ResponseCode': self.cancel_rc})
        if suffix == '/processFinancialReverse':
            return FakeResponse({'ResponseCode': self.reverse_rc, 'TransactionId': int(self._tx or 0)})
        if suffix == '/processFinancialPurchaseQuery':
            n = self._queries + 1
            if (self.scenario == 'red_tras_lectura' and n >= 3) or (
                self.scenario == 'red_un_corte' and n == 2 and not getattr(self, '_cortado', False)
            ):
                self._cortado = True
                raise ConnectionError('simulado: sin respuesta de ITD')
            return FakeResponse(self._query())
        return FakeResponse({'ResponseCode': 999, 'msg': 'endpoint no simulado %s' % suffix})

    def _query(self):
        self._queries += 1
        n, sc = self._queries, self.scenario
        p = getattr(self, '_purchase', {})
        amount, cur = p.get('Amount', '0'), p.get('Currency', '858')
        base = {'TransactionId': self._tx, 'PosID': p.get('PosID')}
        if sc == 'sin_rt':
            return dict(base, ResponseCode=10)
        if sc == 'leida_rt0_aprueba' and n == 2:
            return dict(base, ResponseCode=12, RemainingExpirationTime=0, **_card(amount, cur))
        if sc == 'sin_lectura':
            rt = max(0, 30 - 10 * n)
            return dict(base, ResponseCode=10, RemainingExpirationTime=rt)
        if n == 1:
            return dict(base, ResponseCode=10, RemainingExpirationTime=200)
        if n == 2:
            return dict(base, ResponseCode=12, RemainingExpirationTime=180, **_card(amount, cur))
        if sc == 'itd_999_tras_lectura':
            return {'ResponseCode': 999, 'msg': 'Error no determinado.'}
        if sc == 'rc10_rt0_tras_lectura' and n == 3:
            return dict(base, ResponseCode=10, RemainingExpirationTime=0)
        if sc == 'leida_y_vence':
            return dict(base, ResponseCode=12, RemainingExpirationTime=0, **_card(amount, cur))
        final = dict(base, ResponseCode=0, RemainingExpirationTime=0, TransactionType='C',
                     Batch='010', Ticket='0158', AuthorizationCode='123456', **_card(amount, cur))
        if sc == 'pin_ct':
            final.update(PosResponseCode='CT', PosResponseCodeExtension='10', Acquirer=0)
        else:
            final.update(PosResponseCode='00', TaxRefund='1#19210')
        return final
