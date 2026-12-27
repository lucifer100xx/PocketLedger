"""Explicit external schedule runner. No HTTP route or automatic deployment."""
import argparse,os,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import ledger as L
import guided_schedules as SC
def main():
    parser=argparse.ArgumentParser(description="Run one bounded PocketLedger reminder scan")
    parser.add_argument("--apply",action="store_true",help="Allow actual opted-in private notifications")
    parser.add_argument("--limit",type=int,choices=range(1,51),default=20,metavar="1-50")
    args=parser.parse_args()
    if not args.apply:
        print("Dry run: no database mutation or Telegram requests. Use --apply with TELEGRAM_SCHEDULE_ENABLED=1 to enable.")
        return
    if os.getenv("TELEGRAM_SCHEDULE_ENABLED")!="1":raise SystemExit("Scheduling is disabled; set TELEGRAM_SCHEDULE_ENABLED=1 explicitly.")
    token=os.getenv("TELEGRAM_BOT_TOKEN")
    if not token:raise SystemExit("Set TELEGRAM_BOT_TOKEN privately in the runner environment.")
    if not os.getenv("SUPABASE_URL") or not os.getenv("SUPABASE_SERVICE_ROLE_KEY"):
        raise SystemExit("External runner requires the configured Supabase project; no accidental local DB scan.")
    import bot
    result=SC.run_batch(lambda tid,msg:bot.api(token,"sendMessage",{"chat_id":tid,"text":msg}),limit=args.limit)
    print("Reminder scan: checked=%d, sent=%d"%(result["checked"],result["sent"]))
if __name__=="__main__":main()
