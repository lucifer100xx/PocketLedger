import tempfile, time, unittest
from pathlib import Path
import bot, ledger as L

class ResetThemeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        L.DB = str(Path(self.tmp.name) / "reset.sqlite"); L.init()
        self.a = L.create_user("reset-alice", "fixture-password-one")
        self.b = L.create_user("reset-bob", "fixture-password-two")
        self.n = 20000
        with L.connect(True) as c:
            for u, tid in [(self.a, 101), (self.b, 202)]:
                link = L.link_code(c, u); L.confirm_link(c, u, L.redeem(c, tid, link))
            self.cash = L.wallets(c, self.a)[0]["id"]
            self.other_cash = L.wallets(c, self.b)[0]["id"]
            # Trial data for A, real-looking data for B that must survive.
            c.update("wallets", [("id", "eq", self.cash)], {"opening": 50000})
            L.add_entry(c, self.a, {"kind": "expense", "amount": "100", "wallet_id": self.cash, "category": "Food", "note": "trial"})
            L.add_entry(c, self.a, {"kind": "lend", "amount": "200", "wallet_id": self.cash, "category": "Loans", "person": "Rohan"})
            L.save_budget(c, self.a, {"category": "Food", "period": "monthly", "limit_amount": "5000"})
            L.save_goal(c, self.a, {"name": "Phone", "target": "20000", "saved": "1000"})
            L.save_recurring(c, self.a, {"name": "Internet", "kind": "expense", "amount": "800",
                                         "wallet_id": self.cash, "category": "Bills",
                                         "due": L.today(), "interval": "monthly"})
            c.update("users", [("id", "eq", self.a)], {"theme": "everyday", "telegram_locale": "bn"})
            L.add_entry(c, self.b, {"kind": "income", "amount": "999", "wallet_id": self.other_cash, "category": "Salary"})

    def tearDown(self): self.tmp.cleanup()

    def send(self, text, tid=101, callback=False):
        self.n += 1
        message = {"chat": {"type": "private", "id": tid}, "date": int(time.time())}
        update = {"update_id": self.n,
                  "callback_query": {"id": str(self.n), "from": {"id": tid}, "data": text, "message": message}} if callback else \
                 {"update_id": self.n, "message": {**message, "from": {"id": tid}, "text": text}}
        return bot.handle(update)

    def choose(self, reply, label):
        data = next(b["callback_data"] for row in reply[3]["inline_keyboard"] for b in row if b["text"] == label)
        return self.send(data, callback=True)

    def test_new_account_defaults_to_bangla_pocketbook(self):
        with L.connect() as c:
            self.assertEqual(L.profile(c, self.b)["theme"], "pocketbook")
        app = Path("web/app.js").read_text(); index = Path("web/index.html").read_text()
        self.assertIn("t==='everyday'?'everyday':'pocketbook'", app)
        self.assertIn('data-theme="pocketbook"', index)
        self.assertLess(index.index('value="pocketbook"'), index.index('value="everyday"'))

    def test_settings_has_reset_and_cancel_keeps_data(self):
        settings = self.send("m:settings", callback=True)
        labels = [b["text"] for row in settings[3]["inline_keyboard"] for b in row]
        self.assertIn("↺ হিসাব রিসেট", labels)  # A is in Bangla mode
        preview = self.send("/reset")
        self.assertIn("নতুন করে শুরু", preview[1])
        self.assertIn("2টি লেনদেন", preview[1])
        cancelled = self.choose(preview, "✕ বাতিল")
        self.assertIn("বাতিল", cancelled[1])
        with L.connect() as c:
            self.assertEqual(len(L.list_entries(c, self.a)), 2)

    def test_confirm_resets_only_own_ledger_and_keeps_link(self):
        preview = self.send("/reset")
        done = self.choose(preview, "✓ রিসেট নিশ্চিত করুন")
        self.assertIn("রিসেট হয়েছে", done[1])
        with L.connect() as c:
            self.assertEqual(L.list_entries(c, self.a), [])
            self.assertEqual(L.reset_counts(c, self.a),
                             {"entries": 0, "receipts": 0, "budgets": 0, "goals": 0, "recurring": 0})
            wallets = L.wallets(c, self.a)
            self.assertEqual(len(wallets), 5)
            self.assertTrue(all(w["opening"] == 0 and w["balance"] == 0 for w in wallets))
            profile = L.profile(c, self.a)
            self.assertEqual(profile["telegram_id"], 101)
            self.assertEqual(profile["theme"], "pocketbook")
            self.assertEqual(profile["default_wallet"], self.cash)
            # Other account untouched.
            self.assertEqual(len(L.list_entries(c, self.b)), 1)
        # Bot still works immediately after reset.
        self.assertIn("＋ আয়", str(self.send("/menu")[3]))

    def test_supabase_receipts_select_never_orders_by_missing_id(self):
        # Production receipts PK is (user_id, entry_id) with no id column;
        # ordering a paginated select by id made PostgREST reject reset.
        import store as S
        store = S.SupabaseStore.__new__(S.SupabaseStore)
        seen = {}
        def fake(method, table, params=None, **kw):
            seen["params"] = params
            return ([{"entry_id": 1}], 1) if kw.get("count") else [{"entry_id": 1}]
        store._request = fake
        rows = store.select("receipts", [("user_id", "eq", self.a)], columns=("entry_id",))
        self.assertEqual(rows, [{"entry_id": 1}])
        order = dict(seen["params"])["order"].split(",")
        self.assertIn("entry_id.asc", order)
        self.assertNotIn("id.asc", order)

    def test_changed_counts_abort_reset(self):
        preview = self.send("/reset")
        with L.connect(True) as c:
            L.add_entry(c, self.a, {"kind": "income", "amount": "50", "wallet_id": self.cash, "category": "Gift"})
        result = self.choose(preview, "✓ রিসেট নিশ্চিত করুন")
        self.assertIn("বদলেছে", result[1])
        with L.connect() as c:
            self.assertEqual(len(L.list_entries(c, self.a)), 3)

if __name__ == "__main__":
    unittest.main()
