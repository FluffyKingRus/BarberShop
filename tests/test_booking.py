import tempfile
import unittest
from pathlib import Path
from app import create_app

class BookingTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.app=create_app({"TESTING":True,"SECRET_KEY":"test-only","ADMIN_PASSWORD":"test-only","DATABASE":str(Path(self.tmp.name)/"test.sqlite3"),"DAILY_CAPACITY":1})
        self.a=self.app.test_client()
        self.b=self.app.test_client()
        for c in (self.a,self.b): c.get("/")
        self.day=self.a.get("/api/calendar").json[0]["date"]
    def tearDown(self):
        self.tmp.cleanup()
    def post(self,c,path,p):
        with c.session_transaction() as s: csrf=s["csrf"]
        return c.post("/api/"+path,json=p,headers={"X-CSRF-Token":csrf})
    def booking(self,c,service="haircut"):
        return self.post(c,"bookings",{"date":self.day,"service":service,"name":"Test","comment":""})
    def test_capacity_and_cancel(self):
        a=self.booking(self.a)
        self.assertEqual(a.status_code,201)
        self.assertEqual(self.booking(self.b,"haircut_beard").status_code,409)
        self.assertEqual(self.b.get("/api/bookings").json,[])
        i=a.json["id"]
        self.assertEqual(self.post(self.b,f"bookings/{i}/cancel",{}).status_code,409)
        self.assertEqual(self.post(self.a,f"bookings/{i}/cancel",{}).status_code,200)
        self.assertEqual(self.booking(self.b,"haircut_beard").status_code,201)
    def test_admin(self):
        i=self.booking(self.a).json["id"]
        self.assertEqual(self.b.get("/api/admin").status_code,403)
        self.assertEqual(self.post(self.b,"admin/login",{"password":"test-only"}).status_code,200)
        self.assertEqual(self.post(self.b,f"admin/bookings/{i}",{"status":"completed"}).status_code,409)
        for status in ("confirmed","completed"):
            self.assertEqual(self.post(self.b,f"admin/bookings/{i}",{"status":status}).status_code,200)
        self.assertEqual(self.post(self.a,"reviews",{"rating":5,"text":"Test"}).status_code,200)
        self.assertEqual(self.a.get("/api/reviews").json,[])
    def test_invalid_and_csrf(self):
        self.assertEqual(self.booking(self.a,"sauna").status_code,400)
        self.assertEqual(self.a.post("/api/bookings",json={}).status_code,403)
