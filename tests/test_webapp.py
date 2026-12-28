import hashlib, hmac, json, os, time, unittest
from unittest.mock import patch
from urllib.parse import urlencode
import guided_bot as GB
from pathlib import Path
import server

TOKEN = "123456:fixture-token-for-tests-only-0000"

def init_data(tid=101, auth_date=None, token=TOKEN):
    fields = {"auth_date": str(auth_date or int(time.time())),
              "query_id": "fixture",
              "user": json.dumps({"id": tid, "first_name": "Fixture"})}
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)

class WebAppTests(unittest.TestCase):
    def test_menu_and_section_have_webview_and_website(self):
        rows = GB.menu()[1]["inline_keyboard"]
        flat = [b for row in rows for b in row]
        self.assertTrue(any(b.get("web_app", {}).get("url", "").startswith("https://") for b in flat))
        self.assertTrue(any(b.get("url", "").startswith("https://") for b in flat))
        section = [b for row in GB.section()["inline_keyboard"] for b in row]
        self.assertTrue(any("web_app" in b for b in section))

    def test_valid_init_data_maps_to_linked_user(self):
        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": TOKEN}), \
             patch.object(server.L, "user_by_telegram", return_value=7) as lookup:
            self.assertEqual(server.telegram_webapp_user(init_data()), 7)
            self.assertEqual(lookup.call_args.args[1], 101)

    def test_tampered_and_expired_init_data_rejected(self):
        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": TOKEN}), \
             patch.object(server.L, "user_by_telegram", return_value=7):
            self.assertIsNone(server.telegram_webapp_user(init_data().replace("101", "999")))
            self.assertIsNone(server.telegram_webapp_user(init_data(auth_date=int(time.time()) - 7200)))
            self.assertIsNone(server.telegram_webapp_user("hash=" + "0" * 64))
            self.assertIsNone(server.telegram_webapp_user(None))

    def test_signin_page_has_bot_link_and_bangla_instructions(self):
        html = Path("web/index.html").read_text(encoding="utf-8")
        self.assertIn("https://t.me/Pocketledger_ex_bot", html)
        self.assertIn("নতুন অ্যাকাউন্ট খুলুন", html)
        self.assertIn("কীভাবে শুরু করবেন?", html)
        self.assertIn('id="register"', html)

    def test_every_reply_keeps_main_menu_button(self):
        for mark in (None, {}, GB.markup([[GB.button("✕ Cancel", "x")]]),
                     GB.markup([[GB.web_button()]])):
            rows = GB.with_menu(mark)["inline_keyboard"]
            self.assertTrue(any(b.get("callback_data") == "m:home" for r in rows for b in r))
        # Already present: not duplicated.
        rows = GB.with_menu(GB.section())["inline_keyboard"]
        self.assertEqual(sum(b.get("callback_data") == "m:home" for r in rows for b in r), 1)

if __name__ == "__main__":
    unittest.main()
