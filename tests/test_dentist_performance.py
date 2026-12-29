from datetime import date

from test_app import Base


class TestDentistPerformance(Base):
    def _bill(self, pid, branch, dentist, day, amount, desc="Zirconia crown (demo)", lab=0):
        from app.util import now_str
        inv = self.conn.insert("invoices", {"branch_id": branch, "patient_id": pid, "status": "issued", "number": f"DP-{pid}-{day}-{amount}",
                                            "issued_at": day, "subtotal_cents": amount, "discount_cents": 0, "tax_cents": 0, "total_cents": amount,
                                            "created_at": now_str()})
        self.conn.insert("invoice_items", {"invoice_id": inv, "description": desc, "qty": 1, "unit_price_cents": amount, "amount_cents": amount,
                                           "dentist_id": dentist, "done_on": day, "lab_fee_cents": lab})

    def test_measures_and_leaders(self):
        from app.dentist_performance import awards, compute
        from app.util import now_str
        mal = self.branch("malolos")
        d1 = self.q("SELECT id FROM users WHERE email LIKE 'dentist.malolos%'")["id"]
        d2 = self.conn.insert("users", {"email": "perfdemo2@demo.dentalhaven.test", "name": "Dr. Perf Demo Two", "password_hash": "x",
                                        "role": "dentist", "active": 1, "created_at": now_str()})
        pts = [self.conn.insert("patients", {"first_name": f"Perf{i}", "last_name": "Demo", "chart_no": f"PERF-{i}", "preferred_branch_id": mal,
                                             "created_at": now_str()}) for i in range(4)]
        # previous period (Feb 2031): d1 100,000 ; patient 0 seen by d1
        self._bill(pts[0], mal, d1, "2031-02-10", 10000000)
        # March 2031
        self._bill(pts[0], mal, d1, "2031-03-05", 15000000, lab=3000000)         # returning patient
        self._bill(pts[1], mal, d1, "2031-03-06", 500000, desc="Consultation")    # new, not converted (consult only)
        self._bill(pts[2], mal, d2, "2031-03-07", 300000, desc="Consultation")
        self._bill(pts[2], mal, d2, "2031-03-20", 4000000, desc="Oral prophylaxis")   # new + converted
        self.conn.insert("quotations", {"branch_id": mal, "patient_id": pts[3], "dentist_id": d2, "status": "accepted", "total_cents": 9000000,
                                        "issued_at": "2031-03-08 10:00", "created_at": "2031-03-08 10:00"})
        self.conn.insert("quotations", {"branch_id": mal, "patient_id": pts[3], "dentist_id": d1, "status": "declined", "total_cents": 5000000,
                                        "issued_at": "2031-03-09 10:00", "created_at": "2031-03-09 10:00"})
        rows = {r["dentist_id"]: r for r in compute(self.conn, date(2031, 3, 1), date(2031, 3, 31), [mal])}
        a, b = rows[d1], rows[d2]
        self.assertEqual((a["production"], a["net"], a["visits"], a["per_visit"]), (15500000, 12500000, 2, 7750000))
        self.assertEqual(a["growth"], 55.0)
        self.assertEqual((a["returning"], a["patients"], a["return_rate"]), (1, 2, 50.0))
        self.assertEqual((a["new_patients"], a["converted"]), (1, 0))
        self.assertEqual((b["new_patients"], b["converted"], b["conversion"]), (1, 1, 100.0))
        self.assertEqual((b["presented"], b["accepted"], b["acceptance"], b["accepted_value"]), (1, 1, 100.0, 9000000))
        self.assertEqual(a["acceptance"], 0.0)
        self.assertIsNone(b["growth"])
        win = {x["key"]: x for x in awards(list(rows.values()))}
        self.assertEqual(win["production"]["winner"], a["name"])
        self.assertEqual(win["converted"]["winner"], "Dr. Perf Demo Two")
        self.assertEqual(win["growth"]["winner"], a["name"])
        # the page and CSV
        adm = self.login("admin")
        page = adm.get(f"/staff/reports/dentists?period=custom&from=2031-03-01&to=2031-03-31&branch={mal}").data.decode()
        self.assertIn("Highest earner", page)
        self.assertIn("Dr. Perf Demo Two", page)
        self.assertIn("₱155,000.00", page)
        csv = adm.get(f"/staff/reports/dentists?period=custom&from=2031-03-01&to=2031-03-31&branch={mal}&format=csv").data.decode()
        self.assertIn("Dr. Perf Demo Two", csv)
        # dentists and receptionists don't see it
        self.assertEqual(self.login("dentist.malolos").get("/staff/reports/dentists").status_code, 403)
        self.assertEqual(self.login("reception.malolos").get("/staff/reports/dentists").status_code, 403)
        for p in ("this_month", "last_month", "this_quarter", "last_quarter", "this_year"):
            self.assertEqual(adm.get(f"/staff/reports/dentists?period={p}").status_code, 200)
