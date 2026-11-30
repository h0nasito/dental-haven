"""Merchandise: products, stock per branch, sales with their own receipts and payments (synthetic data only)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app import Base  # noqa: E402


class TestMerch(Base):
    def setUp(self):
        self.b = self.branch("malolos")
        self.paste = self.q("SELECT id FROM merch_products WHERE name = 'Toothpaste - sensitive teeth'")["id"]
        self.amox = self.q("SELECT id, rx_required FROM merch_products WHERE name = 'Amoxicillin 500 mg capsule'")

    def stock(self, pid):
        return self.conn.scalar("SELECT qty FROM merch_stock WHERE product_id = ? AND branch_id = ?", (pid, self.b)) or 0

    def test_products_stock_sale_void(self):
        self.assertEqual(self.amox["rx_required"], 1)
        a = self.login("admin")
        self.assertEqual(a.get("/staff/merch/products").status_code, 200)
        a.post("/staff/merch/products", data={"product_id": self.paste, "name": "Toothpaste - sensitive teeth", "category": "Oral care",
                                              "unit": "tube", "price": "250", "cost": "180", "reorder_level": "3", "active": "1"})
        self.assertEqual(self.q("SELECT price_cents FROM merch_products WHERE id = ?", (self.paste,))["price_cents"], 25000)
        before = self.stock(self.paste)
        a.post("/staff/merch/stock", data={"branch_id": self.b, "action": "in", "product_id": self.paste, "qty": "10", "unit_cost": "175",
                                           "expiry_date": "2027-06-30"})
        self.assertEqual(self.stock(self.paste), before + 10)
        # staff sells 2 (paid in full by default); can't sell more than in stock
        s = self.login("staff.malolos")
        self.assertIn("in stock", s.post("/staff/merch/new", data={"branch_id": self.b, "product_0": self.paste, "qty_0": "999",
                                                                   "pay_method": "cash"}).data.decode())
        r = s.post("/staff/merch/new", data={"branch_id": self.b, "buyer_name": "Walk-in Buyer", "product_0": self.paste, "qty_0": "2",
                                             "pay_method": "cash"})
        self.assertEqual(r.status_code, 302, r.data[:500])
        sale = self.q("SELECT * FROM merch_sales ORDER BY id DESC LIMIT 1")
        self.assertTrue(sale["number"].startswith("MS-"))
        self.assertEqual(sale["total_cents"], 50000)
        self.assertEqual(self.conn.scalar("SELECT SUM(amount_cents) FROM merch_payments WHERE sale_id = ?", (sale["id"],)), 50000)
        self.assertEqual(self.stock(self.paste), before + 8)
        self.assertIn(sale["number"], s.get(f"/staff/merch/{sale['id']}/receipt").data.decode())
        self.assertIn("Walk-in Buyer", s.get("/staff/merch/").data.decode())
        self.assertIn("Toothpaste - sensitive teeth", a.get("/staff/merch/report?from=2000-01-01").data.decode())
        # not a patient bill
        self.assertFalse(self.q("SELECT id FROM invoices WHERE notes LIKE '%MS-%'"))
        # other branches can't open it; staff can't void
        self.assertEqual(self.login("reception.bocaue").get(f"/staff/merch/{sale['id']}").status_code, 404)
        self.assertEqual(s.post(f"/staff/merch/{sale['id']}/void", data={"reason": "x"}).status_code, 403)
        # admin voids payment then sale: stock goes back
        p = self.q("SELECT id FROM merch_payments WHERE sale_id = ?", (sale["id"],))
        a.post(f"/staff/merch/{sale['id']}/payments/{p['id']}/void", data={"reason": "returned"})
        a.post(f"/staff/merch/{sale['id']}/void", data={"reason": "returned"})
        self.assertEqual(self.q("SELECT status FROM merch_sales WHERE id = ?", (sale["id"],))["status"], "void")
        self.assertEqual(self.stock(self.paste), before + 10)
        # count correction
        a.post("/staff/merch/stock", data={"branch_id": self.b, "action": "count", "product_id": self.paste, "counted": "4", "notes": "monthly count"})
        self.assertEqual(self.stock(self.paste), 4)
        # pages
        for url in ("/staff/merch/stock", "/staff/merch/report", "/staff/merch/new"):
            self.assertEqual(a.get(url).status_code, 200, url)

    def test_price_needed_and_access(self):
        a = self.login("admin")
        a.post("/staff/merch/stock", data={"branch_id": self.b, "action": "in", "product_id": self.amox["id"], "qty": "20"})
        r = a.post("/staff/merch/new", data={"branch_id": self.b, "product_0": self.amox["id"], "qty_0": "1", "pay_method": "cash"})
        self.assertIn("enter the price", r.data.decode())
        d = self.login("dentist.malolos")
        self.assertEqual(d.get("/staff/merch/").status_code, 403)
        s = self.login("staff.malolos")
        self.assertEqual(s.get("/staff/merch/products").status_code, 403)
        self.assertEqual(s.post("/staff/merch/stock", data={"branch_id": self.b, "action": "in", "product_id": self.amox["id"], "qty": "1"}).status_code, 403)

    def test_buyer_picked_from_name_suggestions(self):
        a = self.login("admin")
        page = a.get(f"/staff/merch/new?branch_id={self.b}").data.decode()
        self.assertIn('data-suggest-pick="bpid"', page)
        a.post("/staff/merch/stock", data={"branch_id": self.b, "action": "in", "product_id": self.paste, "qty": "5", "unit_cost": "175"})
        pt = self.q("SELECT * FROM patients WHERE preferred_branch_id = ? LIMIT 1", (self.b,))
        r = a.post("/staff/merch/new", data={"branch_id": self.b, "buyer_name": f"{pt['last_name']}, {pt['first_name']}", "buyer_patient_id": pt["id"],
                                             "product_0": self.paste, "qty_0": "1", "price_0": "250", "pay_method": "cash"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.q("SELECT patient_id FROM merch_sales ORDER BY id DESC LIMIT 1")["patient_id"], pt["id"])

    def test_split_payment_cash_and_gcash(self):
        a = self.login("admin")
        a.post("/staff/merch/stock", data={"branch_id": self.b, "action": "in", "product_id": self.paste, "qty": "5", "unit_cost": "175"})
        r = a.post("/staff/merch/new", data={"branch_id": self.b, "buyer_name": "Walk-in Split", "product_0": self.paste, "qty_0": "1",
                                             "price_0": "100", "pay_method": "cash", "pay_amount_2": "50", "pay_method_2": "gcash"})
        self.assertEqual(r.status_code, 302)
        sale = self.q("SELECT * FROM merch_sales ORDER BY id DESC LIMIT 1")
        pays = sorted((p["method"], p["amount_cents"]) for p in self.conn.all("SELECT * FROM merch_payments WHERE sale_id = ?", (sale["id"],)))
        self.assertEqual(pays, [("cash", 5000), ("gcash", 5000)])
        # more than the total is refused
        self.assertIn("be more than the total", a.post("/staff/merch/new", data={
            "branch_id": self.b, "product_0": self.paste, "qty_0": "1", "price_0": "100", "pay_amount": "80", "pay_method": "cash",
            "pay_amount_2": "50", "pay_method_2": "gcash"}).data.decode())


class TestMerchFree(Base):
    setUp = TestMerch.setUp
    stock = TestMerch.stock

    def test_free_items_deduct_stock_without_payment(self):
        a = self.login("admin")
        a.post("/staff/merch/stock", data={"branch_id": self.b, "action": "in", "product_id": self.paste, "qty": "5", "unit_cost": "123"})
        before = self.stock(self.paste)
        s = self.login("staff.malolos")
        page = s.post("/staff/merch/new", data={"branch_id": self.b, "buyer_name": "Walk-in Free", "product_0": self.paste, "qty_0": "2",
                                                "free": "1", "pay_method": "cash"}).data.decode()
        self.assertIn("write the reason", page)
        r = s.post("/staff/merch/new", data={"branch_id": self.b, "buyer_name": "Walk-in Free", "product_0": self.paste, "qty_0": "2",
                                             "price_0": "250", "free": "1", "free_reason": "Freebie with braces (demo)", "pay_method": "cash"})
        self.assertEqual(r.status_code, 302)
        sale = self.q("SELECT * FROM merch_sales ORDER BY id DESC LIMIT 1")
        self.assertEqual((sale["total_cents"], sale["free_reason"]), (0, "Freebie with braces (demo)"))
        self.assertEqual(self.conn.scalar("SELECT COUNT(*) FROM merch_payments WHERE sale_id = ?", (sale["id"],)), 0)
        self.assertEqual(self.stock(self.paste), before - 2)
        self.assertIn("Given for free", s.get(f"/staff/merch/{sale['id']}").data.decode())
        self.assertIn("Given free", a.get("/staff/merch/report?from=2000-01-01").data.decode())

    def test_change_branch_moves_stock_and_payments(self):
        boc = self.branch("bocaue")
        a = self.login("admin")
        for b in (self.b, boc):
            a.post("/staff/merch/stock", data={"branch_id": b, "action": "in", "product_id": self.paste, "qty": "4", "unit_cost": "123"})
        a.post("/staff/merch/products", data={"product_id": self.paste, "name": "Toothpaste - sensitive teeth", "category": "Oral care",
                                              "unit": "tube", "price": "171", "cost": "123", "reorder_level": "0", "active": "1"})
        mal_before = self.stock(self.paste)
        boc_before = self.conn.scalar("SELECT qty FROM merch_stock WHERE product_id = ? AND branch_id = ?", (self.paste, boc))
        a.post("/staff/merch/new", data={"branch_id": self.b, "buyer_name": "Walk-in Branchfix", "product_0": self.paste, "qty_0": "3",
                                         "pay_method": "cash"})
        sale = self.q("SELECT * FROM merch_sales ORDER BY id DESC LIMIT 1")
        self.assertIn("Change branch", a.get(f"/staff/merch/{sale['id']}").data.decode())
        a.post(f"/staff/merch/{sale['id']}/branch", data={"branch_id": boc})
        self.assertEqual(self.q("SELECT branch_id FROM merch_sales WHERE id = ?", (sale["id"],))["branch_id"], boc)
        self.assertEqual(self.q("SELECT branch_id FROM merch_payments WHERE sale_id = ?", (sale["id"],))["branch_id"], boc)
        self.assertEqual(self.stock(self.paste), mal_before)
        self.assertEqual(self.conn.scalar("SELECT qty FROM merch_stock WHERE product_id = ? AND branch_id = ?", (self.paste, boc)), boc_before - 3)
        # another staff member can't move a sale they didn't make
        self.assertEqual(self.login("staff.malolos").post(f"/staff/merch/{sale['id']}/branch", data={"branch_id": self.b}).status_code, 404)
