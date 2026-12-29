from test_app import Base


class TestOrgChart(Base):
    def test_hr_builds_chart_everyone_with_role_views(self):
        from app.util import now_str
        a = self.login("admin")
        page = a.get("/staff/org-chart/").data.decode()
        self.assertIn("The org chart is empty", page)
        a.post("/staff/org-chart/edit", data={"action": "starter"})
        top = self.q("SELECT id FROM org_positions WHERE title = 'CEO'")["id"]
        coo = self.q("SELECT id, parent_id FROM org_positions WHERE title = 'COO'")
        self.assertEqual(coo["parent_id"], top)
        self.assertIsNone(self.q("SELECT parent_id FROM org_positions WHERE id = ?", (top,))["parent_id"])
        om = self.q("SELECT id, parent_id FROM org_positions WHERE title = 'Operations Manager'")
        self.assertEqual(om["parent_id"], coo["id"])
        hd = self.q("SELECT id FROM org_positions WHERE title = 'Head Dentist'")
        self.assertEqual(self.q("SELECT parent_id FROM org_positions WHERE id = ?", (hd["id"],))["parent_id"], om["id"])
        lab = self.q("SELECT id FROM org_positions WHERE title = 'Laboratory'")["id"]
        self.assertEqual({r["title"] for r in self.conn.all("SELECT title FROM org_positions WHERE parent_id = ?", (lab,))},
                         {"Laboratory Receptionist", "Digital Department", "Conventional Department"})
        self.assertEqual({r["title"] for r in self.conn.all("SELECT title FROM org_positions WHERE parent_id = ?", (hd["id"],))},
                         {"Senior Dentists", "Resident Dentists"})
        logi = self.q("SELECT id, parent_id FROM org_positions WHERE title = 'Logistics'")
        self.assertEqual(logi["parent_id"], om["id"])
        self.assertEqual({r["title"] for r in self.conn.all("SELECT title FROM org_positions WHERE parent_id = ?", (logi["id"],))},
                         {"Inventory", "Supplies"})
        for t in ("Auditor", "Marketing", "Engineering / Maintenance"):
            self.assertTrue(self.q("SELECT id FROM org_positions WHERE title = ?", (t,)))
        # on a started chart, only missing boxes are added
        self.conn.execute("DELETE FROM org_positions WHERE title = 'Auditor'")
        n = self.conn.scalar("SELECT COUNT(*) FROM org_positions")
        a.post("/staff/org-chart/edit", data={"action": "starter"})
        self.assertEqual(self.conn.scalar("SELECT COUNT(*) FROM org_positions"), n + 1)
        self.assertEqual(self.q("SELECT parent_id FROM org_positions WHERE title = 'Auditor'")["parent_id"], top)
        # names: an employee and a typed name
        emp = self.conn.insert("employees", {"full_name": "Org Demo Dentist", "position": "Head Dentist", "active": 1, "created_at": now_str()})
        a.post("/staff/org-chart/edit", data={"action": "add_member", "position_id": hd["id"], "employee_id": emp})
        a.post("/staff/org-chart/edit", data={"action": "add_member", "position_id": top, "name": "Owner Demo"})
        r = a.post("/staff/org-chart/edit", data={"action": "add_member", "position_id": hd["id"], "employee_id": emp}, follow_redirects=True)
        self.assertIn("already in this box", r.data.decode())
        # can't report to a position under itself
        dents = self.q("SELECT id FROM org_positions WHERE title = 'Senior Dentists'")["id"]
        r = a.post("/staff/org-chart/edit", data={"action": "save", "position_id": hd["id"], "title": "Head Dentist", "parent_id": dents},
                   follow_redirects=True)
        self.assertIn("report to itself or to a position under it", r.data.decode())
        # can't remove a box with boxes under it
        r = a.post("/staff/org-chart/edit", data={"action": "delete", "position_id": hd["id"]}, follow_redirects=True)
        self.assertIn("Move or remove the positions under it first", r.data.decode())
        # a receptionist (view only) sees the names, no edit button; can't edit
        rec = self.login("reception.malolos")
        view = rec.get("/staff/org-chart/").data.decode()
        self.assertIn("Org Demo Dentist", view)
        self.assertIn("Owner Demo", view)
        self.assertNotIn("Edit chart", view)
        self.assertEqual(rec.post("/staff/org-chart/edit", data={"action": "add", "title": "X"}).status_code, 403)
        # without the view permission: no access
        self.conn.execute("DELETE FROM role_permissions WHERE role = 'receptionist' AND permission = 'orgchart.view'")
        self.assertEqual(rec.get("/staff/org-chart/").status_code, 403)
        self.conn.execute("INSERT INTO role_permissions (role, permission) VALUES ('receptionist', 'orgchart.view')")
        # HR can edit
        hr = self.q("SELECT email FROM users WHERE role = 'hr' OR access_role = 'hr' LIMIT 1")
        if hr:
            h = self.login(hr["email"].split("@")[0])
            self.assertIn("Edit chart", h.get("/staff/org-chart/").data.decode())
