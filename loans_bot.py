"""Private loan command parsing and chat presentation; all mutations use ledger."""
import re, time
import ledger as L

EXAMPLES = ("loan dilam 2000 Rohan ke cash | loan nilam 500 Karim theke bkash\n"
            "loan dilam Rohan e 1000 | loan er tk ferot pailam 500 Rohan er theke\n"
            "Rohan loan er tk ferot dilo | loan mitiye dici 200\n"
            "lend 1000 to Rahim bkash | collect 300 from Rahim cash\n"
            "borrow 500 from Karim cash | repay 200 to Karim bkash\n"
            "Wallet na bolle Cash dhora hobe (confirm screen-e dekhabe).\n"
            "Optional: lend 1000 to Rahim via bkash due YYYY-MM-DD")
HELP = ("+500 from baba | -100 food bkash | transfer 500 cash to nagad\n"+EXAMPLES+
        "\nLoan entries require /confirmloan CODE or /cancelloan CODE (10 min)."
        "\n/loans [page N] · /loan NAME [page N] · /due [page N]"
        "\n/loanreminders on|off · /balance · /today · /month · /undo · /wallets"
        "\nRecords only; no money is transferred. Only your linked account is accessible.")

def is_loan(text):
    return bool(re.match(r"^/?(?:lend|collect|borrow|repay)(?:\s|$)",text,re.I))

def parse(c,u,text):
    text=" ".join(text.translate(L.DIGITS).split())
    m=re.fullmatch(r"/?(lend|collect|borrow|repay)\s+([\d,.]+)\s+(to|from|কে|থেকে)\s+(.+)",text,re.I)
    if not m:raise L.Invalid(EXAMPLES)
    kind,a,direction,tail=m.groups();kind=kind.lower()
    expected={"to","কে"} if kind in {"lend","repay"} else {"from","থেকে"}
    if direction.lower() not in expected:raise L.Invalid(EXAMPLES)
    due=None
    suffix=re.search(r"\s+due\s+(\S+)$",tail,re.I)
    if suffix:
        due=suffix.group(1);tail=tail[:suffix.start()].strip()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",due):raise L.Invalid("Use due YYYY-MM-DD.")
        due=L.valid_date(due)
    elif re.search(r"\s+due$",tail,re.I):raise L.Invalid("Use due YYYY-MM-DD.")
    byname={}
    for w in c.select("wallets",[("user_id","eq",u)]):
        byname.setdefault(L.person_key(w["name"]),[]).append(w["id"])
    def resolve(name):
        matches=byname.get(L.person_key(name),[])
        if len(matches)!=1:
            raise L.Invalid("Wallet name is ambiguous. Rename it on the website." if matches else "Unknown wallet. Use /wallets and your account name.")
        return matches[0]
    wallet=L.profile(c,u)["default_wallet"];person=tail
    # Quote a name ending with a wallet word; "via WALLET" strictly validates
    # an explicit wallet. Otherwise match the longest known suffix.
    if tail.startswith(('"',"'")):
        quoted=re.fullmatch(r"(['\"])(.*?)\1(?:\s+(.*))?",tail)
        if not quoted:raise L.Invalid("Close the quoted person name; optionally add via WALLET.")
        person=quoted.group(2);rest=(quoted.group(3) or "").strip()
        if rest:
            rest=re.sub(r"^(via|wallet)\s+","",rest,flags=re.I)
            wallet=resolve(rest)
    else:
        explicit=re.search(r"\s+(?:via|wallet)\s+(.+)$",tail,re.I)
        if explicit:
            person=tail[:explicit.start()].strip();wallet=resolve(explicit.group(1))
        else:
            tail_key=L.person_key(tail)
            for name in sorted(byname,key=len,reverse=True):
                if tail_key.endswith(" "+name):
                    # Strip original suffix by words, not lowercase character count.
                    wallet=resolve(name);person=" ".join(tail.split()[:-len(name.split())]);break
                if tail_key==name:
                    raise L.Invalid("Enter a person, or quote a name matching a wallet name.")
    person=L.clean(" ".join(person.split()),100,True)
    L.amount(a)
    return {"kind":kind,"amount":a,"wallet_id":wallet,"category":"Loans","person":person,
            "note":kind.title()+" · "+person,"loan_due":due}

def page_args(argument,person=False):
    arg=argument.strip();p=1
    m=re.search(r"(?:^|\s+)(?:page|--page)\s+(\d+)$",arg,re.I)
    if m:p=int(m.group(1));arg=arg[:m.start()].strip()
    elif not person and arg.isdigit():p=int(arg);arg=""
    if p<1 or p>100000 or (not person and arg):raise L.Invalid("Use /loans page 2 or /due page 2.")
    if person:
        if len(arg)>=2 and arg[0] in "'\"" and arg[-1]==arg[0]:arg=arg[1:-1]
        arg=L.clean(arg,100,True)
    return arg,p

def paged(lines,p,command,size=10):
    n=max(1,(len(lines)+size-1)//size)
    if p>n:raise L.Invalid(f"No page {p}. There are {n} page(s).")
    body="\n".join(lines[(p-1)*size:p*size])
    if n>1:body+=f"\nPage {p}/{n}"+(f" · Next: {command} page {p+1}" if p<n else "")
    return body

def debt_line(d,direction):
    return f"{direction.title()}: {L.money(d[direction])} · {L.loan_status(d,direction)}"

def loans_report(c,u,p=1):
    debts=L.debts(c,u)
    if not debts:return "No loan history. "+EXAMPLES
    total_r=sum(d["receivable"] for d in debts.values());total_p=sum(d["payable"] for d in debts.values())
    lines=[name+"\n"+debt_line(d,"receivable")+" | "+debt_line(d,"payable")+
           (f"\nNext due: {d['next_due']}" if d["next_due"] else "")
           for name,d in sorted(debts.items(),key=lambda x:L.person_key(x[0]))]
    return f"Loans & dues\nTotal receivable: {L.money(total_r)}\nTotal payable: {L.money(total_p)}\n\n"+paged(lines,p,"/loans",7)

def person_report(c,u,person,p=1):
    d=L.debt_for(c,u,person)
    if not d:return "No loan history for this person in your linked account."
    es=L.loan_entries(c,u,person)
    lines=[f"{e['day']} · {e['kind'].title()} {L.money(e['amount'])} · {e['wallet']}"+
           (f" · due {e['loan_due']}" if e.get("loan_due") else "") for e in reversed(es)]
    return (f"Loan history: {person}\n"+debt_line(d,"receivable")+"\n"+debt_line(d,"payable")+
            f"\nLent {L.money(d['lend_total'])}; collected {L.money(d['collect_total'])}. "+
            f"Borrowed {L.money(d['borrow_total'])}; repaid {L.money(d['repay_total'])}."+
            (f"\nNext due: {d['next_due']}" if d["next_due"] else "")+
            f"\n\n{len(es)} record(s), newest first\n"+paged(lines,p,"/loan "+person,12))

def due_report(c,u,p=1):
    lines=[f"Recurring · {r['name']}: {L.money(r['amount'])} · {r['due']}" for r in L.due_recurring(c,u)]
    lines += [f"Loan · {name}: {i['direction']} {L.money(i['remaining'])} · {i['due']} ({'overdue' if i['due']<L.today() else 'due today'})"
              for name,i in L.due_loans(c,u)]
    return "Due recurring items & loans\n"+paged(lines,p,"/due",12) if lines else "No due recurring items or loans."

def result_text(c,u,result):
    status=result.get("status");d=result.get("draft")
    if status in {"pending","saved"}:
        ws=L.wallets(c,u) if status=="saved" else c.select("wallets",[("user_id","eq",u)]);w=next((w for w in ws if w["id"]==d["wallet_id"]),None)
        if not w:return "Wallet unavailable. Please send a new loan command."
        detail=f"{d['kind'].title()}: {L.money(d['amount'])} · {d['person']}\nWallet: {w['name']}"
        if d.get("loan_due"):detail+=f"\nDue: {d['loan_due']}"
        if status=="pending":
            remaining=max(0,d["expires"]-int(time.time()))
            return "Confirm this ledger entry (no money will move):\n"+detail+f"\nNo balance changed yet.\n/confirmloan {d['code']}\n/cancelloan {d['code']}\nExpires in {remaining//60}m {remaining%60}s."
        db=L.debt_for(c,u,d["person"]);direction="receivable" if d["kind"] in {"lend","collect"} else "payable"
        return "Saved "+detail+f"\n{w['name']}: {L.money(w['balance'])}\n"+(debt_line(db,direction) if db else "No current outstanding loan history")+f"\nTotal wallet balance: {L.money(sum(w['balance'] for w in ws))}"
    if status=="overpayment":return "Cannot record more than the outstanding amount: "+L.money(result.get("outstanding",0))+". Send a corrected command."
    return {"confirmed":"Already confirmed; no duplicate recorded. /undo reverses your last eligible Telegram entry.",
            "cancelled":"Loan request cancelled; no entry recorded.","expired":"Loan request expired. Send a new command.",
            "stale":"This command is too old. Send it again.","unlinked":"Telegram link changed. Reconnect and send a new command.",
            "invalid":"Loan request unavailable. Check the code or send a new command."}.get(status,"Unable to record this request. Try again.")

def command(c,u,tid,message_date,update_id,cmd,arg):
    if cmd=="/loans":return loans_report(c,u,page_args(arg)[1])
    if cmd=="/loan":
        if not arg:raise L.Invalid("Use /loan Rahim (the name in your ledger).")
        person,p=page_args(arg,True);return person_report(c,u,person,p)
    if cmd=="/due":return due_report(c,u,page_args(arg)[1])
    if cmd in {"/confirmloan","/cancelloan"}:
        code=arg.strip().upper()
        if not re.fullmatch(r"[A-F0-9]{8}",code):raise L.Invalid("Use "+cmd+" CODE from the loan preview.")
        action=L.confirm_loan if cmd=="/confirmloan" else L.cancel_loan
        return result_text(c,u,action(c,u,tid,message_date,code))
    if cmd=="/loanreminders":
        if arg.lower() not in {"on","off",""}:raise L.Invalid("Use /loanreminders on or /loanreminders off.")
        if message_date<int(time.time())-L.LOAN_TTL:raise L.Invalid("This command is too old. Send it again.")
        if arg and L.mark_notified(c,u,"loan-reminder-pref:"+str(update_id)):
            L.loan_reminders(c,u,tid,arg.lower()=="on")
        enabled=L.loan_reminders(c,u,tid)
        return ("Loan reminders "+("enabled" if enabled else "disabled")+
                ". Scheduled loan counts also require enabling Due reminders under Settings and an operator-enabled scheduler; /due works anytime. No debtor is contacted.")
    return None
