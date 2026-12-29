from test_app import Base


class TestEvalWho(Base):
    def _form(self, admin, who):
        admin.post("/staff/evaluations/new", data={"title": f"Who demo {'-'.join(who) or 'none'}", "questions": "Is it done?",
                                                   "target": ["Finance Officer"], "answered_by": who, "allow_na": "1"})
        return self.q("SELECT * FROM evaluation_forms WHERE title = ?", (f"Who demo {'-'.join(who) or 'none'}",))

    def test_tick_several_groups(self):
        from app.util import now_str
        a = self.login("admin")
        page = a.get("/staff/evaluations/new").data.decode()
        self.assertIn("Who can evaluate", page)
        self.assertIn('name="answered_by" value="head_staff"', page)
        self.assertIsNone(self._form(a, []))                       # at least one group
        f = self._form(a, ["dentists", "head_staff"])
        self.assertEqual(f["answered_by"], "dentists,head_staff")
        a.post(f"/staff/evaluations/{f['id']}/status", data={"action": "open"})
        self.conn.insert("employees", {"full_name": "Finance Demo", "position": "Finance Officer", "active": 1, "created_at": now_str()})
        # a dentist can answer (Dentists ticked)
        self.assertEqual(self.login("dentist.malolos").get(f"/staff/evaluations/f/{f['slug']}").status_code, 200)
        # a receptionist can't, until her position is Head Staff
        rec = self.q("SELECT id FROM users WHERE email LIKE 'reception.malolos%'")["id"]
        r = self.login("reception.malolos")
        self.assertEqual(r.get(f"/staff/evaluations/f/{f['slug']}").status_code, 403)
        emp = self.q("SELECT id FROM employees WHERE user_id = ?", (rec,))
        if emp:
            self.conn.execute("UPDATE employees SET position = 'Head Staff', active = 1 WHERE id = ?", (emp["id"],))
        else:
            self.conn.insert("employees", {"user_id": rec, "full_name": "Head Staff Demo", "position": "Head Staff", "active": 1, "created_at": now_str()})
        self.assertEqual(r.get(f"/staff/evaluations/f/{f['slug']}").status_code, 200)
        # management only: the dentist can't
        g2 = self._form(a, ["management"])
        a.post(f"/staff/evaluations/{g2['id']}/status", data={"action": "open"})
        self.assertEqual(self.login("dentist.malolos").get(f"/staff/evaluations/f/{g2['slug']}").status_code, 403)
        lst = a.get("/staff/evaluations/").data.decode()
        self.assertIn("Dentists, Head Staff", lst)
        self.assertIn(f'/staff/evaluations/{f["id"]}/edit', lst)                # Edit straight from the list
