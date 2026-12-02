from odoo import models
from odoo.fields import Domain


class ProductProduct(models.Model):
    _inherit = "product.product"

    def _run_avco(self, at_date=None, lot=None, method="realtime"):
        """Native Odoo 19 replay with chronological receipts and cost resets.

        A later-created opening may predate a purchase receipt. Also, several
        cost resets can fall between two moves; all must precede that move.
        This computes values only and never rewrites the manual history.
        """
        self.ensure_one()
        moves_domain = Domain([
            ("product_id", "=", self.id), ("company_id", "=", self.env.company.id),
        ])
        if lot:
            moves_domain &= Domain([("move_line_ids.lot_id", "in", lot.id)])
        if at_date:
            moves_domain &= Domain([("date", "<=", at_date)])
        moves_in = self.env["stock.move"].search(
            moves_domain & Domain(["|", ("is_in", "=", True), ("is_dropship", "=", True)]),
            order="date, id",
        )
        moves_out = self.env["stock.move"]
        if method == "realtime":
            moves_out = moves_out.search(
                moves_domain & Domain(["|", ("is_out", "=", True), ("is_dropship", "=", True)]),
                order="date, id",
            )
        value_domain = Domain([
            ("product_id", "=", self.id), ("company_id", "=", self.env.company.id),
            ("move_id", "=", False),
        ])
        if lot:
            value_domain &= Domain(["|", ("lot_id", "=", lot.id), ("lot_id", "=", False)])
        else:
            value_domain &= Domain([("lot_id", "=", False)])
        if at_date:
            value_domain &= Domain([("date", "<=", at_date)])
        values = self.env["product.value"].search(value_domain, order="date, id")
        quantity = cost = total = 0.0
        if values and moves_in and values[-1].date > moves_in[-1].date:
            quantity = lot.product_qty if lot else self.with_context(to_date=at_date).qty_available
            return values[-1].value, values[-1].value * quantity
        for move in (moves_in | moves_out).sorted("date, id"):
            while values and move.date > values[0].date:
                cost = values[0].value
                total = cost * quantity
                values = values[1:]
            if move.is_in or move.is_dropship:
                in_qty = move._get_valued_qty()
                in_value = move.value
                if at_date or move.is_dropship:
                    if (at_date and move.is_in and not in_value
                            and move.location_id.usage == "inventory" and not move.purchase_line_id):
                        # A done zero-valued inventory adjustment is historical
                        # evidence, not an invitation to inject today's cost.
                        manual = move._get_manual_value(in_qty, at_date)
                        in_value = manual["value"] if manual["quantity"] else 0.0
                    else:
                        in_value = move._get_value(at_date=at_date)
                if lot:
                    lot_qty = move._get_valued_qty(lot)
                    in_value = in_value * lot_qty / in_qty
                    in_qty = lot_qty
                if quantity < 0 and quantity + in_qty >= 0:
                    total = (quantity + in_qty) / in_qty * in_value
                else:
                    total += in_value
                quantity += in_qty
                cost = total / quantity if quantity else 0.0
            if move.is_out or move.is_dropship:
                out_qty = move._get_valued_qty()
                total -= out_qty * cost
                quantity -= out_qty
        return cost, total
