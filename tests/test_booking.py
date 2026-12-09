import tempfile,unittest,sqlite3
from pathlib import Path
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from app import create_app

class BookingTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.app=create_app({"TESTING":True,"SECRET_KEY":"test-only","ADMIN_PASSWORD":"test-only","DATABASE":str(Path(self.tmp.name)/"test.sqlite3"),"DEMO_MASTERS":False,"MASTERS":{"marx":[{"id":1,"name":"A"},{"id":2,"name":"B"}],"krasrab":[{"id":3,"name":"C"}]}})
        self.a=self.app.test_client(); self.b=self.app.test_client()
        for c in (self.a,self.b): c.get("/")
        self.day=(datetime.now(ZoneInfo("Asia/Krasnoyarsk")).date()+timedelta(days=1)).isoformat()
    def tearDown(self): self.tmp.cleanup()
    def post(self,c,path,p):
        with c.session_transaction() as s: csrf=s["csrf"]
        return c.post("/api/"+path,json=p,headers={"X-CSRF-Token":csrf})
    def data(self,**kw):
        return dict({"date":self.day,"branch":"marx","service":"haircut","name":"Test","comment":"","start_minute":600,"barber_id":None,"extras":[]},**kw)
    def book(self,c,**kw): return self.post(c,"bookings",self.data(**kw))
    def slots(self,branch="marx",barber=""):
        return self.a.get(f"/api/slots?branch={branch}&date={self.day}&barber={barber}").json
    def test_overlap_and_any(self):
        self.assertEqual(len(self.slots()),23)
        a=self.book(self.a,barber_id=1); self.assertEqual(a.status_code,201)
        self.assertEqual(next(x for x in self.slots() if x["start"]==630)["count"],1)
        self.assertEqual(self.book(self.b,barber_id=1,start_minute=630).status_code,409)
        b=self.book(self.b,start_minute=630); self.assertEqual(b.status_code,201);self.assertEqual(b.json["barber_id"],2)
        self.assertEqual(self.book(self.a,start_minute=630).status_code,409)
        self.assertEqual(self.book(self.a,barber_id=1,start_minute=660).status_code,201)
        self.assertEqual(self.book(self.b,branch="krasrab").status_code,201)
    def test_quote_and_end_of_day(self):
        q=self.post(self.a,"quote",self.data(service="haircut_beard",extras=["wax","peeling"])).json
        self.assertEqual(q["total"],1450);self.assertEqual(q["duration_minutes"],90)
        self.assertEqual(self.book(self.a,start_minute=1200,extras=["wax"]).status_code,409)
        self.assertEqual(self.book(self.a,extras=["styling"]).status_code,400)
        self.assertEqual(self.book(self.a,extras=["wax","wax"]).status_code,400)
        b=self.book(self.a,service="haircut_beard",extras=["wax"],barber_id=1)
        self.assertEqual(b.json["duration_minutes"],90)
        self.assertEqual(self.book(self.b,barber_id=1,start_minute=660).status_code,409)
        self.assertEqual(self.book(self.b,barber_id=1,start_minute=690).status_code,201)
    def test_admin_cancel_reviews_blocks(self):
        i=self.book(self.a,barber_id=1).json["id"]
        self.assertEqual(self.b.get("/api/admin").status_code,403)
        self.assertEqual(self.post(self.b,f"bookings/{i}/cancel",{}).status_code,409)
        self.assertEqual(self.post(self.b,"admin/login",{"password":"test-only"}).status_code,200)
        for status in ("confirmed","completed"):
            self.assertEqual(self.post(self.b,f"admin/bookings/{i}",{"status":status}).status_code,200)
        self.assertEqual(self.post(self.a,"reviews",{"rating":5,"text":"Test"}).status_code,200)
        self.assertEqual(self.post(self.b,"admin/blocks",{"branch":"marx","date":self.day,"blocked":"1"}).status_code,200)
        self.assertEqual(self.slots(),[]);self.assertTrue(self.slots("krasrab"))
    def test_validation(self):
        self.assertEqual(self.book(self.a,branch="bad").status_code,400)
        self.assertEqual(self.book(self.a,barber_id=3).status_code,400)
        self.assertEqual(self.book(self.a,start_minute=615).status_code,400)
        self.assertEqual(self.a.post("/api/bookings",json={}).status_code,403)
        self.assertEqual(self.book(self.a,service="bad").status_code,400)
    def test_cancel_releases_slot(self):
        i=self.book(self.a,barber_id=1).json["id"]
        self.assertEqual(self.post(self.a,f"bookings/{i}/cancel",{}).status_code,200)
        self.assertEqual(self.book(self.b,barber_id=1).status_code,201)
    def test_catalog(self):
        d=self.a.get("/api/catalog").json
        self.assertEqual(len(d["main"]),5);self.assertEqual(len(d["extras"]),5)
        self.assertIn(b"calendarDialog",self.a.get("/").data)
