# -*- coding: utf-8 -*-
"""Tests del modelo de codigos de barra adicionales y de la carga al PDV."""
from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install")
class TestMultiBarcode(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.producto = cls.env["product.product"].create({
            "name": "Producto con codigos",
            "barcode": "7730000000001",
            "available_in_pos": True,
            "sale_ok": True,
        })
        cls.otro = cls.env["product.product"].create({
            "name": "Otro producto",
            "barcode": "7730000000002",
            "available_in_pos": True,
            "sale_ok": True,
        })
        cls.Alt = cls.env["product.barcode.alt"]

    def test_alta_basica(self):
        """Un codigo adicional queda enlazado a la variante y a la plantilla."""
        codigo = self.Alt.create({
            "product_id": self.producto.id,
            "barcode": "ALT-001",
        })
        self.assertEqual(codigo.product_id, self.producto)
        self.assertEqual(codigo.product_tmpl_id, self.producto.product_tmpl_id)
        self.assertIn(codigo, self.producto.alt_barcode_ids)

    def test_se_limpian_los_espacios(self):
        """El codigo se guarda sin espacios al principio ni al final."""
        codigo = self.Alt.create({
            "product_id": self.producto.id,
            "barcode": "  ALT-002  ",
        })
        self.assertEqual(codigo.barcode, "ALT-002")

    def test_no_se_repite_entre_adicionales(self):
        """Dos productos no pueden compartir el mismo codigo adicional."""
        self.Alt.create({"product_id": self.producto.id, "barcode": "ALT-003"})
        with self.assertRaises(ValidationError):
            self.Alt.create({"product_id": self.otro.id, "barcode": "ALT-003"})

    def test_no_pisa_un_codigo_nativo(self):
        """Un adicional no puede ser el codigo principal de otro producto."""
        with self.assertRaises(ValidationError):
            self.Alt.create({
                "product_id": self.producto.id,
                "barcode": "7730000000002",
            })

    def test_el_mismo_producto_puede_repetir_su_nativo(self):
        """Cargar el nativo del propio producto no se considera choque."""
        codigo = self.Alt.create({
            "product_id": self.producto.id,
            "barcode": "7730000000001",
        })
        self.assertTrue(codigo.exists())

    def test_vacio_rechazado(self):
        """Un codigo en blanco no se guarda."""
        with self.assertRaises(ValidationError):
            self.Alt.create({"product_id": self.producto.id, "barcode": "   "})

    def test_se_borra_con_el_producto(self):
        """El ondelete cascade limpia los codigos al borrar el producto."""
        producto = self.env["product.product"].create({
            "name": "Efimero",
            "available_in_pos": True,
        })
        codigo = self.Alt.create({
            "product_id": producto.id,
            "barcode": "ALT-BORRAR",
        })
        producto.unlink()
        self.assertFalse(codigo.exists())

    def test_alta_desde_la_plantilla(self):
        """Pasando solo la plantilla, se resuelve la unica variante."""
        codigo = self.Alt.create({
            "product_tmpl_id": self.producto.product_tmpl_id.id,
            "barcode": "ALT-TMPL",
        })
        self.assertEqual(codigo.product_id, self.producto)

    def _plantilla_con_variantes(self):
        """Plantilla de dos variantes, para los casos de eleccion."""
        atributo = self.env["product.attribute"].create({
            "name": "Talle",
            "value_ids": [
                (0, 0, {"name": "S"}),
                (0, 0, {"name": "M"}),
            ],
        })
        plantilla = self.env["product.template"].create({
            "name": "Remera",
            "available_in_pos": True,
            "attribute_line_ids": [(0, 0, {
                "attribute_id": atributo.id,
                "value_ids": [(6, 0, atributo.value_ids.ids)],
            })],
        })
        self.assertGreater(plantilla.product_variant_count, 1)
        return plantilla

    def test_alta_desde_plantilla_con_variantes_falla(self):
        """Con varias variantes hay que elegir cual, no se adivina."""
        plantilla = self._plantilla_con_variantes()
        with self.assertRaises(ValidationError):
            self.Alt.create({
                "product_tmpl_id": plantilla.id,
                "barcode": "ALT-REMERA",
            })

    def test_alta_desde_plantilla_eligiendo_la_variante(self):
        """La columna Variante de la pestana: el One2many manda las dos cosas.

        El alta llega con product_tmpl_id (lo pone el One2many de la plantilla)
        y con product_id (lo elige el usuario). Gana la variante elegida y la
        plantilla queda recalculada por el related, sin escribirse.
        """
        plantilla = self._plantilla_con_variantes()
        variante = plantilla.product_variant_ids[1]
        codigo = self.Alt.create({
            "product_tmpl_id": plantilla.id,
            "product_id": variante.id,
            "barcode": "ALT-REMERA-M",
        })
        self.assertEqual(codigo.product_id, variante)
        self.assertEqual(codigo.product_tmpl_id, plantilla)

    def test_el_indice_llega_al_pdv(self):
        """_pos_data_process arma el diccionario codigo -> id de producto."""
        self.Alt.create({"product_id": self.producto.id, "barcode": "ALT-PDV"})
        sesion = self.env["pos.session"]
        cargado = {
            "product.barcode.alt": sesion._get_pos_ui_product_barcode_alt(
                sesion._loader_params_product_barcode_alt()
            ),
        }
        sesion._pos_forum_indexar_codigos(cargado)
        indice = cargado["pos_forum_alt_barcodes"]
        self.assertEqual(indice.get("ALT-PDV"), self.producto.id)

    def test_el_modelo_esta_en_la_lista_de_carga(self):
        """El PDV sabe que tiene que traerse el modelo."""
        self.assertIn(
            "product.barcode.alt",
            self.env["pos.session"]._pos_ui_models_to_load(),
        )

    def test_producto_fuera_del_pdv_no_viaja(self):
        """Un codigo de un producto que no esta en el PDV no se manda."""
        fuera = self.env["product.product"].create({
            "name": "No va al PDV",
            "available_in_pos": False,
            "sale_ok": True,
        })
        self.Alt.create({"product_id": fuera.id, "barcode": "ALT-FUERA"})
        sesion = self.env["pos.session"]
        registros = sesion._get_pos_ui_product_barcode_alt(
            sesion._loader_params_product_barcode_alt()
        )
        self.assertNotIn("ALT-FUERA", [r["barcode"] for r in registros])

    def test_fallback_de_servidor_por_codigo_adicional(self):
        """El producto no cargado en el PDV se encuentra por el adicional."""
        self.Alt.create({"product_id": self.producto.id, "barcode": "ALT-RPC"})
        resultado = self.env["pos.session"].find_product_by_barcode("ALT-RPC")
        self.assertEqual(resultado.get("product_id"), [self.producto.id])

    def test_fallback_respeta_el_codigo_nativo(self):
        """El nativo sigue ganando: el super resuelve primero."""
        resultado = self.env["pos.session"].find_product_by_barcode(
            "7730000000001"
        )
        self.assertEqual(resultado.get("product_id"), [self.producto.id])

    def test_fallback_sin_coincidencia(self):
        """Un codigo que no existe sigue devolviendo vacio."""
        self.assertFalse(
            self.env["pos.session"].find_product_by_barcode("NO-EXISTE")
        )
