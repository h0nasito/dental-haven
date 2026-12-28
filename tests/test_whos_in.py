from test_app import Base


class TestWhosIn(Base):
    def test_dashboard_shows_present_and_on_leave_per_branch(self):
        from app.util import now_str, today
        d = today().isoformat()
        mal, boc = self.branch("malolos"), self.branch("bocaue")
        e1 = self.conn.insert("employees", {"full_name": "Present Demo One", "position": "Assistant", "primary_branch_id": mal, "active": 1, "created_at": now_str()})
        e2 = self.conn.insert("employees", {"full_name": "Leave Demo Two", "position": "Receptionist", "primary_branch_id": mal, "active": 1, "created_at": now_str()})
        e3 = self.conn.insert("employees", {"full_name": "Bocaue Demo Three", "position": "Assistant", "primary_branch_id": boc, "active": 1, "created_at": now_str()})
        self.conn.insert("time_records", {"employee_id": e1, "branch_id": mal, "work_date": d, "time_in": "08:05", "late_minutes": 5, "created_at": now_str()})
        self.conn.insert("time_records", {"employee_id": e3, "branch_id": boc, "work_date": d, "time_in": "07:55", "time_out": "17:00", "created_at": now_str()})
        self.conn.insert("leave_requests", {"employee_id": e2, "branch_id": mal, "leave_type": "sick", "start_date": d, "end_date": d, "days": 1,
                                            "reason": "Private demo reason", "status": "approved", "created_at": now_str()})
        page = self.login("admin").get("/staff/").data.decode()
        self.assertIn("Who's in today", page)
        part = page.split('class="card whos-in"')[1].split("</section>")[0]
        self.assertIn("Present Demo One", part)
        self.assertIn("8:05 AM", part)
        self.assertIn("Late 5 min", part)
        self.assertIn("Leave Demo Two", part)
        self.assertIn("On leave", part)
        self.assertNotIn("Private demo reason", part)          # the reason / kind of leave stays on the leave form
        self.assertIn("Bocaue Demo Three", part)
        self.assertIn("Timed out", part)
        # every employee sees it, all branches, but not who was late
        rec = self.login("reception.malolos").get("/staff/").data.decode()
        rpart = rec.split('class="card whos-in"')[1].split("</section>")[0]
        self.assertIn("Present Demo One", rpart)
        self.assertIn("Bocaue Demo Three", rpart)
        self.assertIn("Leave Demo Two", rpart)
        self.assertNotIn("Late 5 min", rpart)
        self.assertNotIn("Private demo reason", rpart)
