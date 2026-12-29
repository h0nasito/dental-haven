from test_app import Base


class TestBudget(Base):
    def _exp(self, branch, cat, amount, day="2031-05-10", dept="", status="posted"):
        from app.util import now_str
        return self.conn.insert("expenses", {"branch_id": branch, "expense_date": day, "category": cat, "amount_cents": amount, "status": status,
                                             "department": dept, "created_at": now_str()})

    def test_budget_vs_actual(self):
        from app.util import now_str
        mal, boc = self.branch("malolos"), self.branch("bocaue")
        self._exp(mal, "Dental supplies", 1500000)                      # Logistics (from the category)
        self._exp(mal, "Dental supplies", 900000)
        self._exp(mal, "Marketing & advertising", 500000, dept="Marketing")
        self._exp(boc, "Electricity", 800000)                           # not budgeted
        self._exp(mal, "Dental supplies", 999999, status="draft")       # drafts don't count
        lab = self.q("SELECT id FROM laboratories LIMIT 1")["id"]
        self.conn.insert("lab_expenses", {"lab_id": lab, "expense_date": "2031-05-03", "category": "Lab materials & supplies",
                                          "amount_cents": 300000, "created_at": now_str()})
        a = self.login("admin")
        post = lambda **kw: a.post("/staff/budget/lines", data={"month": "2031-05", **kw})
        post(place=f"b:{mal}", category="Dental supplies", amount="20000")
        post(place="all", department="Marketing", amount="10000")
        post(place="lab", amount="5000")
        r = a.post("/staff/budget/lines", data={"month": "2031-05", "place": f"b:{mal}", "category": "Dental supplies", "amount": "1"},
                   follow_redirects=True)
        self.assertIn("already a line", r.data.decode())
        from app.budget import report
        rep = report(self.conn, "2031-05")
        lines = {(l["place"], l["department"], l["category"]): l for l in rep["lines"]}
        sup = lines[(f"b:{mal}", "", "Dental supplies")]
        self.assertEqual((sup["amount_cents"], sup["actual"], sup["left"], sup["pct"]), (2000000, 2400000, -400000, 120))
        self.assertEqual(lines[("all", "Marketing", "")]["actual"], 500000)
        self.assertEqual(lines[("lab", "", "")]["actual"], 300000)
        self.assertEqual(rep["unbudgeted_total"], 800000)
        self.assertEqual(rep["spent"], 1500000 + 900000 + 500000 + 800000 + 300000)
        dept = {x["name"]: x for x in rep["by_department"]}
        self.assertEqual(dept["Logistics"]["actual"], 2400000)
        self.assertEqual(dept["Laboratory"]["actual"], 300000)
        page = a.get("/staff/budget/?month=2031-05").data.decode()
        self.assertIn("Budget allocation", page)
        self.assertIn("over by ₱4,000.00", page)
        self.assertIn("Not in any budget", a.get("/staff/budget/?month=2031-05&view=unbudgeted").data.decode())
        # copy to next month
        a.post("/staff/budget/lines", data={"month": "2031-06", "action": "copy"})
        self.assertEqual(self.conn.scalar("SELECT COUNT(*) FROM budget_lines WHERE month = '2031-06'"), 3)
        self.assertIn("Dental supplies", a.get("/staff/budget/?month=2031-05&format=csv").data.decode())
        # super admin only
        for who in ("hr.malolos", "reception.malolos", "dentist.malolos"):
            try:
                c = self.login(who)
            except Exception:
                continue
            self.assertEqual(c.get("/staff/budget/").status_code, 403)
            self.assertEqual(c.post("/staff/budget/lines", data={"month": "2031-05", "amount": "1"}).status_code, 403)

    def test_expense_department_saved(self):
        a = self.login("admin")
        mal = self.branch("malolos")
        a.post("/staff/expenses/", data={"branch_id": mal, "expense_date": "2026-05-11", "category": "Miscellaneous", "department": "Marketing",
                                          "item": "Budget demo tarpaulin", "amount": "1200", "method": "cash", "not_signed_reason": "x"})
        e = self.q("SELECT department FROM expenses WHERE item = 'Budget demo tarpaulin'")
        self.assertIsNotNone(e)
        self.assertEqual(e["department"], "Marketing")
