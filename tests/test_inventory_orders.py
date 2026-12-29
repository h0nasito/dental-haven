"""Monthly order lists: start (pre-filled with low stock), add items, submit, return, approve, order, receive into stock."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app import Base  # noqa: E402


class TestInventoryOrders(Base):
    def setUp(self):
        super().setUp()
        from app.util import now_str
        self.loc = self.q("SELECT * FROM inventory_locations WHERE branch_id = ? LIMIT 1", (self.branch("malolos"),))
        self.item = self.q("SELECT * FROM inventory_items WHERE active = 1 ORDER BY id LIMIT 1")
        self.conn.execute("DELETE FROM inventory_stock WHERE location_id = ? AND item_id = ?", (self.loc["id"], self.item["id"]))
        self.conn.execute("INSERT INTO inventory_stock (location_id, item_id, qty, reorder_level, updated_at) VALUES (?, ?, 2, 5, ?)",
                          (self.loc["id"], self.item["id"], now_str()))
        self.conn.execute("UPDATE inventory_orders SET status = 'cancelled'")
        self.month = f"2030-{(id(self) % 12) + 1:02d}"

    def start(self, c):
        r = c.post("/staff/inventory/orders", data={"location_id": self.loc["id"], "for_month": self.month})
        self.assertEqual(r.status_code, 302, r.data[:300])
        return int(r.headers["Location"].rstrip("/").split("/")[-1])

    def test_full_flow(self):
        staff = self.login("staff.malolos")
        oid = self.start(staff)
        line = self.q("SELECT * FROM inventory_order_lines WHERE order_id = ? AND item_id = ?", (oid, self.item["id"]))
        self.assertEqual(line["qty"], 8)                    # back to 2 x reorder level (10) - 2 in stock
        # same branch + month again goes to the existing list
        self.assertEqual(self.start(staff), oid)
        staff.post(f"/staff/inventory/orders/{oid}", data={"action": "add", "item": "Special bur (demo)", "qty": "3", "unit": "piece", "price": "150"})
        free = self.q("SELECT * FROM inventory_order_lines WHERE order_id = ? AND item_id IS NULL", (oid,))
        self.assertEqual((free["qty"], free["unit_price_cents"]), (3, 15000))
        staff.post(f"/staff/inventory/orders/{oid}", data={"action": "submit", f"qty_{line['id']}": "10", f"note_{line['id']}": "x"})
        o = self.q("SELECT * FROM inventory_orders WHERE id = ?", (oid,))
        self.assertEqual(o["status"], "submitted")
        self.assertEqual(self.q("SELECT qty FROM inventory_order_lines WHERE id = ?", (line["id"],))["qty"], 10)
        # staff can't approve
        self.assertEqual(staff.post(f"/staff/inventory/orders/{oid}", data={"action": "approve"}).status_code, 403)
        admin = self.login("admin")
        admin.post(f"/staff/inventory/orders/{oid}", data={"action": "return", "review_note": "Too many"})
        self.assertEqual(self.q("SELECT status FROM inventory_orders WHERE id = ?", (oid,))["status"], "draft")
        staff.post(f"/staff/inventory/orders/{oid}", data={"action": "submit"})
        admin.post(f"/staff/inventory/orders/{oid}", data={"action": "approve", f"approved_{line['id']}": "6"})
        self.assertEqual(self.q("SELECT approved_qty FROM inventory_order_lines WHERE id = ?", (line["id"],))["approved_qty"], 6)
        # bought over the counter: received straight from "approved" (no incoming shipment)
        admin.post(f"/staff/inventory/orders/{oid}", data={"action": "receive", f"received_{line['id']}": "5", f"received_{free['id']}": "3"})
        self.assertEqual(self.q("SELECT status FROM inventory_orders WHERE id = ?", (oid,))["status"], "received")
        self.assertEqual(self.q("SELECT qty FROM inventory_stock WHERE location_id = ? AND item_id = ?", (self.loc["id"], self.item["id"]))["qty"], 7)
        self.assertIsNotNone(self.q("SELECT id FROM inventory_moves WHERE item_id = ? AND kind = 'received' AND note LIKE 'Order list #%'", (self.item["id"],)))
        self.assertIn("order checklist", admin.get(f"/staff/inventory/orders/{oid}/print").data.decode())
        # voiding a received list (super admin / "Void inventory order approval") takes the stock back out; staff can't
        self.assertEqual(staff.post(f"/staff/inventory/orders/{oid}", data={"action": "void", "void_reason": "mistake"}).status_code, 403)
        self.assertIn("Void order list", admin.get(f"/staff/inventory/orders/{oid}").data.decode())
        admin.post(f"/staff/inventory/orders/{oid}", data={"action": "void", "void_reason": ""})
        self.assertEqual(self.q("SELECT status FROM inventory_orders WHERE id = ?", (oid,))["status"], "received")   # reason needed
        admin.post(f"/staff/inventory/orders/{oid}", data={"action": "void", "void_reason": "Received twice by mistake"})
        self.assertEqual(self.q("SELECT status FROM inventory_orders WHERE id = ?", (oid,))["status"], "cancelled")
        self.assertEqual(self.q("SELECT qty FROM inventory_stock WHERE location_id = ? AND item_id = ?", (self.loc["id"], self.item["id"]))["qty"], 2)

    def test_undo_approval(self):
        staff = self.login("staff.malolos")
        oid = self.start(staff)
        staff.post(f"/staff/inventory/orders/{oid}", data={"action": "submit"})
        admin = self.login("admin")
        admin.post(f"/staff/inventory/orders/{oid}", data={"action": "approve"})
        admin.post(f"/staff/inventory/orders/{oid}", data={"action": "ordered"})
        admin.post(f"/staff/inventory/orders/{oid}", data={"action": "unapprove", "void_reason": "Approved by mistake"})
        o = self.q("SELECT * FROM inventory_orders WHERE id = ?", (oid,))
        self.assertEqual((o["status"], o["approved_by"]), ("submitted", None))
        self.assertIn("Approved by mistake", o["review_note"])
        # a person given the permission can do it
        from app.util import now_str
        uid = self.q("SELECT id FROM users WHERE email LIKE 'staff.malolos@%'")["id"]
        admin.post(f"/staff/inventory/orders/{oid}", data={"action": "approve"})
        self.conn.execute("INSERT INTO user_permissions (user_id, permission, granted) VALUES (?, 'inventory.order_void', 1)", (uid,))
        self.login("staff.malolos").post(f"/staff/inventory/orders/{oid}", data={"action": "unapprove", "void_reason": "Wrong items"})
        self.assertEqual(self.q("SELECT status FROM inventory_orders WHERE id = ?", (oid,))["status"], "submitted")
        self.conn.execute("DELETE FROM user_permissions WHERE user_id = ?", (uid,))

    def test_access(self):
        d = self.login("dentist.malolos")
        self.assertEqual(d.get("/staff/inventory/orders").status_code, 403)
        self.assertEqual(self.login("staff.malolos").get("/staff/inventory/orders").status_code, 200)

    def test_reminder_before_month_end(self):
        from datetime import date
        from unittest import mock
        from app.views import inventory_orders as io
        with self.app.app_context(), mock.patch.object(io, "today", return_value=date(2031, 1, 28)):
            from app.db import get_db
            n = io.run_reminders(get_db())
            self.assertGreaterEqual(n, 1)
            self.assertEqual(io.run_reminders(get_db()), 0)   # once per branch per month
        self.assertIsNotNone(self.q("SELECT id FROM notifications WHERE kind = 'inventory_order_due'"))
        with self.app.app_context(), mock.patch.object(io, "today", return_value=date(2031, 3, 10)):
            from app.db import get_db
            self.assertEqual(io.run_reminders(get_db()), 0)   # not yet near month end

    def test_total_order_all_branches(self):
        staff = self.login("staff.malolos")
        oid = self.start(staff)
        line = self.q("SELECT * FROM inventory_order_lines WHERE order_id = ? AND item_id = ?", (oid, self.item["id"]))
        staff.post(f"/staff/inventory/orders/{oid}", data={"action": "submit"})
        # a second branch orders the same item
        loc2 = self.q("SELECT * FROM inventory_locations WHERE branch_id = ? LIMIT 1", (self.branch("guiguinto"),))
        r = staff.post("/staff/inventory/orders", data={"location_id": loc2["id"], "for_month": self.month})
        oid2 = int(r.headers["Location"].rstrip("/").split("/")[-1])
        staff.post(f"/staff/inventory/orders/{oid2}", data={"action": "add", "item": self.item["name"], "qty": "5"})
        staff.post(f"/staff/inventory/orders/{oid2}", data={"action": "submit"})
        admin = self.login("admin")
        admin.post(f"/staff/inventory/orders/{oid}", data={"action": "approve", f"approved_{line['id']}": "6"})
        admin.post(f"/staff/inventory/orders/{oid2}", data={"action": "approve"})
        q2 = self.conn.scalar("SELECT SUM(COALESCE(approved_qty, qty)) FROM inventory_order_lines WHERE order_id = ? AND item_id = ?", (oid2, self.item["id"]))
        page = admin.get(f"/staff/inventory/orders/total?month={self.month}").data.decode()
        self.assertIn("Total order", page)
        row = page.split(self.item["name"])[1][:400]
        from app.views.inventory import fmt_qty
        self.assertIn(f"<strong>{fmt_qty(6 + q2)}</strong>", row)
        self.assertIn(admin.get(f"/staff/inventory/orders/total?month={self.month}&print=1").status_code, (200,))
        admin.post("/staff/inventory/orders/total", data={"action": "ordered", "month": self.month, "which": "approved"})
        self.assertEqual(self.q("SELECT status FROM inventory_orders WHERE id = ?", (oid,))["status"], "ordered")
        self.assertEqual(staff.get(f"/staff/inventory/orders/total?month={self.month}").status_code, 403)

    def test_inventory_staff_can_get_lab_inventory(self):
        lab_loc = self.q("SELECT l.*, lab.name AS lab_name FROM inventory_locations l JOIN laboratories lab ON lab.id = l.laboratory_id WHERE l.active = 1 LIMIT 1")
        if not lab_loc:
            self.skipTest("no laboratory inventory location in the demo data")
        uid = self.q("SELECT id FROM users WHERE email LIKE 'staff.malolos@%'")["id"]
        link = f'href="/staff/inventory/{lab_loc["id"]}"'
        page = self.login("staff.malolos").get("/staff/inventory").data.decode()
        self.assertNotIn(link, page)
        self.conn.execute("INSERT INTO user_permissions (user_id, permission, granted) VALUES (?, 'inventory.labs', 1)", (uid,))
        page = self.login("staff.malolos").get("/staff/inventory").data.decode()
        self.assertIn(link, page)
        self.conn.execute("DELETE FROM user_permissions WHERE user_id = ?", (uid,))


class TestOrderSuppliers(TestInventoryOrders):
    """Suppliers list, a supplier on each order line, and the checklist printed by supplier."""
    test_full_flow = test_undo_approval = test_access = test_reminder_before_month_end = None
    test_total_order_all_branches = test_inventory_staff_can_get_lab_inventory = None

    def test_suppliers_and_checklist(self):
        admin = self.login("admin")
        page = admin.get("/staff/inventory/orders/suppliers").data.decode()
        for name in ("Shopee", "Lazada", "Pinduoduo", "Alphadent"):
            self.assertIn(name, page)
        admin.post("/staff/inventory/orders/suppliers", data={"name": "Demo Dental Depot", "kind": "distributor", "link": "depot.example.com"})
        sup = self.q("SELECT * FROM suppliers WHERE name = 'Demo Dental Depot'")
        self.assertEqual(sup["link"], "https://depot.example.com")
        r = admin.post("/staff/inventory/orders/suppliers", data={"name": "shopee"}, follow_redirects=True)
        self.assertIn("already in the list", r.data.decode())
        self.conn.execute("UPDATE inventory_items SET supplier = 'Alphadent' WHERE id = ?", (self.item["id"],))
        staff = self.login("staff.malolos")
        oid = self.start(staff)
        line = self.q("SELECT * FROM inventory_order_lines WHERE order_id = ? AND item_id = ?", (oid, self.item["id"]))
        self.assertEqual(line["supplier"], "Alphadent")                        # from the item
        staff.post(f"/staff/inventory/orders/{oid}", data={"action": "add", "item": "Cotton rolls (demo)", "qty": "4", "unit": "pack",
                                                           "price": "85", "supplier": "Shopee"})
        staff.post(f"/staff/inventory/orders/{oid}", data={"action": "add", "item": "Mixing tips (demo)", "qty": "2", "unit": "pack", "price": "300"})
        free = self.q("SELECT * FROM inventory_order_lines WHERE order_id = ? AND name = 'Cotton rolls (demo)'", (oid,))
        self.assertEqual((free["supplier"], free["unit_price_cents"]), ("Shopee", 8500))
        # change a line's supplier and price on save
        staff.post(f"/staff/inventory/orders/{oid}", data={"action": "save", f"qty_{free['id']}": "5", f"supplier_{free['id']}": "Lazada",
                                                           f"price_{free['id']}": "80"})
        free = self.q("SELECT * FROM inventory_order_lines WHERE id = ?", (free["id"],))
        self.assertEqual((free["qty"], free["supplier"], free["unit_price_cents"]), (5, "Lazada", 8000))
        sheet = staff.get(f"/staff/inventory/orders/{oid}/print").data.decode()
        self.assertIn("Supplies order checklist", sheet)
        for name in ("Alphadent", "Lazada", "No supplier set"):
            self.assertIn(name, sheet)
        self.assertLess(sheet.index("Alphadent"), sheet.index("Lazada"))
        self.assertLess(sheet.index("Lazada"), sheet.index("No supplier set"))
        self.assertIn("Subtotal · Lazada", sheet)
        self.assertIn("₱400.00", sheet)                                            # 5 × 80
        self.assertIn('class="box"', sheet)
        self.assertIn("Qty received", sheet)
        # renaming a supplier follows open order lists
        admin.post("/staff/inventory/orders/suppliers", data={"id": self.q("SELECT id FROM suppliers WHERE name = 'Lazada'")["id"], "name": "Lazada PH",
                                                             "kind": "online"})
        self.assertEqual(self.q("SELECT supplier FROM inventory_order_lines WHERE id = ?", (free["id"],))["supplier"], "Lazada PH")
        # a receptionist without inventory order access can't edit suppliers
        self.assertIn(self.login("reception.malolos").post("/staff/inventory/orders/suppliers", data={"name": "X"}).status_code, (302, 403))


class TestIncomingShipments(TestInventoryOrders):
    """Ordered supply lists become one incoming shipment per supplier; receiving them fills stock and closes the order."""
    test_full_flow = test_undo_approval = test_access = test_reminder_before_month_end = None
    test_total_order_all_branches = test_inventory_staff_can_get_lab_inventory = None

    PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8"
           b"\xcf\xc0\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82")

    def test_shipments_flow(self):
        from io import BytesIO
        self.conn.execute("UPDATE inventory_items SET supplier = 'Alphadent' WHERE id = ?", (self.item["id"],))
        staff = self.login("staff.malolos")
        oid = self.start(staff)
        staff.post(f"/staff/inventory/orders/{oid}", data={"action": "add", "item": "Cotton rolls (demo)", "qty": "4", "unit": "pack",
                                                           "price": "85", "supplier": "Shopee"})
        staff.post(f"/staff/inventory/orders/{oid}", data={"action": "submit"})
        admin = self.login("admin")
        admin.post(f"/staff/inventory/orders/{oid}", data={"action": "approve"})
        admin.post(f"/staff/inventory/orders/{oid}", data={"action": "ordered"})
        ships = {s["supplier"]: s for s in self.conn.all("SELECT * FROM shipments WHERE order_id = ?", (oid,))}
        self.assertEqual(set(ships), {"Alphadent", "Shopee"})
        # the old one-step receive is refused now
        r = admin.post(f"/staff/inventory/orders/{oid}", data={"action": "receive"}, follow_redirects=True)
        self.assertIn("has incoming shipments", r.data.decode())
        page = staff.get("/staff/inventory/shipments/").data.decode()
        self.assertIn("Incoming Shipments", page)
        self.assertIn("no tracking no. yet", page)
        alpha = ships["Alphadent"]
        staff.post(f"/staff/inventory/shipments/{alpha['id']}", data={"action": "details", "courier": "J&T Express", "tracking_no": "JT0001DEMO",
                                                                      "expected_on": "2020-01-01"})
        self.assertEqual(self.q("SELECT tracking_no FROM shipments WHERE id = ?", (alpha["id"],))["tracking_no"], "JT0001DEMO")
        self.assertIn("Late", staff.get("/staff/inventory/shipments/").data.decode())
        ln = self.q("SELECT * FROM shipment_lines WHERE shipment_id = ?", (alpha["id"],))
        before = self.conn.scalar("SELECT qty FROM inventory_stock WHERE location_id = ? AND item_id = ?", (self.loc["id"], self.item["id"])) or 0
        # a photo is required
        r = staff.post(f"/staff/inventory/shipments/{alpha['id']}", data={"action": "receive", f"arrived_{ln['id']}": "1", f"qty_{ln['id']}": "3"},
                       follow_redirects=True)
        self.assertIn("Add a photo", r.data.decode())
        # part arrives: stock goes up by 3, shipment partly arrived
        staff.post(f"/staff/inventory/shipments/{alpha['id']}", data={"action": "receive", f"arrived_{ln['id']}": "1", f"qty_{ln['id']}": "3",
                                                                      "photo": (BytesIO(self.PNG), "parcel.png")}, content_type="multipart/form-data")
        self.assertEqual(self.q("SELECT status FROM shipments WHERE id = ?", (alpha["id"],))["status"], "partial")
        mid = self.conn.scalar("SELECT qty FROM inventory_stock WHERE location_id = ? AND item_id = ?", (self.loc["id"], self.item["id"]))
        self.assertEqual(mid, before + 3)
        # the rest arrives: only the difference is added
        staff.post(f"/staff/inventory/shipments/{alpha['id']}", data={"action": "receive", f"arrived_{ln['id']}": "1", f"qty_{ln['id']}": str(int(ln["qty"]))})
        self.assertEqual(self.q("SELECT status FROM shipments WHERE id = ?", (alpha["id"],))["status"], "arrived")
        self.assertEqual(self.conn.scalar("SELECT qty FROM inventory_stock WHERE location_id = ? AND item_id = ?", (self.loc["id"], self.item["id"])),
                         before + ln["qty"])
        self.assertEqual(self.q("SELECT status FROM inventory_orders WHERE id = ?", (oid,))["status"], "ordered")    # Shopee still coming
        # Shopee: cancelled by the seller -> the order is received
        staff.post(f"/staff/inventory/shipments/{ships['Shopee']['id']}", data={"action": "cancel", "reason": "Seller cancelled (demo)"})
        self.assertEqual(self.q("SELECT status FROM inventory_orders WHERE id = ?", (oid,))["status"], "received")
        self.assertEqual(staff.get(f"/staff/inventory/shipments/{alpha['id']}/photo").status_code, 200)
        self.assertIn("Incoming shipment checklist", staff.get(f"/staff/inventory/shipments/{alpha['id']}/print").data.decode())
        # no access without inventory rights
        self.assertEqual(self.login("dentist.malolos").get("/staff/inventory/shipments/").status_code, 403)


class TestSuppliesTotal(TestInventoryOrders):
    """The month's supply orders added up per branch and supplier, for finance."""
    test_full_flow = test_undo_approval = test_access = test_reminder_before_month_end = None
    test_total_order_all_branches = test_inventory_staff_can_get_lab_inventory = None

    def test_monthly_total(self):
        self.conn.execute("UPDATE inventory_items SET unit_price_cents = 10000, supplier = 'Alphadent' WHERE id = ?", (self.item["id"],))
        staff = self.login("staff.malolos")
        oid = self.start(staff)
        line = self.q("SELECT * FROM inventory_order_lines WHERE order_id = ? AND item_id = ?", (oid, self.item["id"]))
        staff.post(f"/staff/inventory/orders/{oid}", data={"action": "add", "item": "Masks (demo)", "qty": "2", "unit": "box", "price": "95",
                                                           "supplier": "Shopee"})
        staff.post(f"/staff/inventory/orders/{oid}", data={"action": "add", "item": "No price (demo)", "qty": "1", "unit": "pc"})
        staff.post(f"/staff/inventory/orders/{oid}", data={"action": "submit"})
        admin = self.login("admin")
        page = admin.get(f"/staff/inventory/orders/cost?month={self.month}").data.decode()
        self.assertIn("No approved supply orders", page)                    # submitted lists aren't counted yet
        admin.post(f"/staff/inventory/orders/{oid}", data={"action": "approve", f"approved_{line['id']}": "3"})
        page = admin.get(f"/staff/inventory/orders/cost?month={self.month}").data.decode()
        self.assertIn("₱490.00", page)                                       # 3 × 100 + 2 × 95
        self.assertIn("Alphadent", page)
        self.assertIn("Shopee", page)
        self.assertIn("without a price", page)
        csv = admin.get(f"/staff/inventory/orders/cost?month={self.month}&format=csv").data.decode()
        self.assertIn("Masks (demo)", csv)
        # finance (expenses access) can see it; a dentist can't
        self.conn.execute("INSERT OR IGNORE INTO role_permissions (role, permission) VALUES ('cashier', 'expenses.view')")
        cashier = self.q("SELECT email FROM users WHERE role = 'cashier' OR access_role = 'cashier' LIMIT 1")
        if cashier:
            self.assertEqual(self.login(cashier["email"].split("@")[0]).get("/staff/inventory/orders/cost").status_code, 200)
        self.assertEqual(self.login("dentist.malolos").get("/staff/inventory/orders/cost").status_code, 403)
