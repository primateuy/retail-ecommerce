# -*- coding: utf-8 -*-
"""Carga de los codigos adicionales al Punto de Venta.

ATENCION: este es uno de los dos archivos atados a la version del PDV.

En 17.0 la carga se declara con _pos_ui_models_to_load / _loader_params_<modelo>
/ _get_pos_ui_<modelo>. En 18.0 y 19.0 ese mecanismo ya no existe: se reemplaza
por _load_pos_data_models() en pos.session y _load_pos_data_fields() /
_load_pos_data_domain() definidos en el propio modelo. Ver el README.
"""
import logging

from odoo import models

_logger = logging.getLogger(__name__)


class PosSession(models.Model):
    _inherit = "pos.session"

    def _pos_ui_models_to_load(self):
        """Suma el modelo de codigos adicionales a los que viajan al PDV."""
        resultado = super()._pos_ui_models_to_load()
        if "product.barcode.alt" not in resultado:
            resultado.append("product.barcode.alt")
        return resultado

    def _loader_params_product_barcode_alt(self):
        """Solo los codigos de productos que el PDV efectivamente carga.

        El dominio replica el de product.product para no mandar codigos de
        productos que no estan disponibles en el punto de venta.
        """
        return {
            "search_params": {
                "domain": [
                    ("product_id.available_in_pos", "=", True),
                    ("product_id.sale_ok", "=", True),
                ],
                "fields": ["barcode", "product_id"],
            },
        }

    def _get_pos_ui_product_barcode_alt(self, params):
        return self.env["product.barcode.alt"].search_read(**params["search_params"])

    def _pos_forum_indexar_codigos(self, loaded_data):
        """Arma el indice codigo -> id de producto que consume el JS.

        Se manda el diccionario ya armado y no la lista de registros para no
        recorrerla en el navegador en cada busqueda.
        """
        indice = {}
        for registro in loaded_data.get("product.barcode.alt", []):
            if registro.get("product_id"):
                indice[registro["barcode"]] = registro["product_id"][0]
        loaded_data["pos_forum_alt_barcodes"] = indice
        return indice

    def _pos_data_process(self, loaded_data):
        super()._pos_data_process(loaded_data)
        self._pos_forum_indexar_codigos(loaded_data)

    def find_product_by_barcode(self, barcode):
        """Fallback de servidor para un producto que no esta cargado en el PDV.

        El core busca solo por product.barcode; si no encuentra nada, se
        reintenta contra los codigos adicionales.
        """
        resultado = super().find_product_by_barcode(barcode)
        if resultado:
            return resultado

        adicional = self.env["product.barcode.alt"].search(
            [
                ("barcode", "=", (barcode or "").strip()),
                ("product_id.available_in_pos", "=", True),
                ("product_id.sale_ok", "=", True),
            ],
            limit=1,
        )
        if adicional:
            return {"product_id": [adicional.product_id.id]}
        return resultado
