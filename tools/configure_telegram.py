"""Verify a Telegram bot or explicitly configure its webhook. Never print tokens."""
import argparse, getpass, json, os, re, sys, urllib.request, urllib.error
from urllib.parse import urlsplit

def main():
    ap=argparse.ArgumentParser(description="PocketLedger Telegram webhook setup (no credentials in command arguments)")
    ap.add_argument("--apply",action="store_true",help="Set the webhook to the chosen PocketLedger HTTPS origin.")
    args=ap.parse_args()
    token=os.getenv("TELEGRAM_BOT_TOKEN") or getpass.getpass("BotFather token (hidden): ")
    if not re.fullmatch(r"\d+:[A-Za-z0-9_-]{20,}",token):raise SystemExit("Invalid token format.")
    def call(method,payload=None):
        request=urllib.request.Request("https://api.telegram.org/bot"+token+"/"+method,data=json.dumps(payload or {}).encode(),headers={"Content-Type":"application/json"},method="POST")
        try:
            with urllib.request.urlopen(request,timeout=20) as response:data=json.load(response)
        except Exception:raise SystemExit("Telegram API request failed. Check token and connectivity (token hidden).")
        if not data.get("ok"):raise SystemExit("Telegram API rejected the request.")
        return data["result"]
    identity=call("getMe")
    username=identity.get("username","")
    if not identity.get("is_bot") or not re.fullmatch(r"[A-Za-z0-9_]{5,32}",username):raise SystemExit("Invalid bot identity.")
    configured=os.getenv("TELEGRAM_BOT_USERNAME","").lstrip("@")
    if configured and configured.casefold()!=username.casefold():raise SystemExit("Configured username does not match the token's bot.")
    print("Bot username:",username)
    origin=os.getenv("PUBLIC_ORIGIN","https://pocketledger.zerostudio.tech").rstrip("/")
    target=urlsplit(origin)
    if target.scheme!="https" or not target.netloc or target.username or target.password or target.path or target.query or target.fragment:
        raise SystemExit("PUBLIC_ORIGIN must be the exact HTTPS site origin.")
    url=origin+"/api/telegram/webhook"
    if args.apply:
        secret=os.getenv("TELEGRAM_WEBHOOK_SECRET") or getpass.getpass("Same webhook secret as Vercel (hidden): ")
        if not re.fullmatch(r"[A-Za-z0-9_-]{32,256}",secret):raise SystemExit("Use a random webhook secret of 32–256 URL-safe characters.")
        if input("Set webhook for @"+username+" to "+url+"? Type APPLY: ")!="APPLY":raise SystemExit("Cancelled.")
        if call("setWebhook",{"url":url,"secret_token":secret,"allowed_updates":["message","callback_query"],"drop_pending_updates":False,"max_connections":4}) is not True:raise SystemExit("Webhook was not confirmed.")
    info=call("getWebhookInfo")
    print("Webhook matches this site:",info.get("url")==url)
    print("Callback buttons enabled:", "callback_query" in (info.get("allowed_updates") or []))
    print("Pending updates:",info.get("pending_update_count","unknown"))
    print("Webhook reports a last error:",bool(info.get("last_error_date")))
    if args.apply and (info.get("url")!=url or "callback_query" not in (info.get("allowed_updates") or [])):raise SystemExit("Webhook target or callback verification failed.")
    print("Test using two separate accounts and their own private bot chats. No token or secret has been printed.")
if __name__=="__main__":main()
