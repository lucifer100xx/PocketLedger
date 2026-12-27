"""Recognize explicit single income/expense statements, never post automatically."""
import re,unicodedata
import ledger as L
from natural_loans import AMOUNT,CURRENCY,WALLET_NAMES,STOP,token_pattern,default_cash

PATTERNS={"income":r"(?:income|deposit|জমা|আয়|আয়|বেতন\s+পেলাম|received|pailam|pelam|পাইলাম|পেলাম)","expense":r"(?:expense|spent|খরচ\s+(?:করলাম|হলো|হল)|khoroch\s+(?:korlam|hoilo|holo)|khoroch|khoroc|খরচ)"}
def parse(text,wallets,aliases):
    text=unicodedata.normalize('NFC',text.translate(L.DIGITS)).strip()
    if not text or text.startswith(('/', '+','-')):return None
    work=re.sub(r"[;:/!?।]+",' ',text);work=re.sub(r"৳(?=\d)",' ৳ ',work);work=re.sub(r"(?<=\d)(?:tk|taka|bdt|টাকা)(?!\w)",r" \g<0>",work,flags=re.I);work=' '.join(work.split())
    matches=[(kind,m) for kind,pat in PATTERNS.items() for m in re.finditer(r"(?<!\S)"+pat+r"(?!\S)",work,re.I)]
    if not matches:return None
    if re.search(r'(?<!\S)(?:dhar|ঋণ|ধার|loan|লোন|ferot|ফেরত|mitiye|porishodh|shodh|মিটিয়ে|পরিশোধ|শোধ|repay|transfer|ট্রান্সফার)(?!\S)',work,re.I):raise L.Invalid("Clarify whether this is a loan, transfer, income or expense using the menu.")
    if '?' in text or len(matches)!=1 or re.search(r"(?<!\S)(?:na|not|don't|didn't|nai|না|নাই|নেই|হবে)(?!\S)",work,re.I):raise L.Invalid("Clarify one completed transaction at a time.")
    kind,m=matches[0];work=work[:m.start()]+' '+work[m.end():];d={}
    if re.search(r'(?<!\w)[+-]\s*\d',work):raise L.Invalid("Use a positive amount without a sign.")
    nums=list(AMOUNT.finditer(work))
    if len(nums)>1:raise L.Invalid("More than one amount. Enter one transaction at a time.")
    if nums:
        m=nums[0];a=m.group();L.amount(a);d['amount']=a;work=work[:m.start()]+' '+work[m.end():]
    if re.search(r'\d',work):raise L.Invalid("Unclear amount or date. Enter one explicit amount in BDT.")
    work=CURRENCY.sub(' ',work);matched={};spans=[]
    for w in wallets:
        for alias in [w['name'],*WALLET_NAMES.get(L.person_key(w['name']),[])]:
            for m in re.finditer(token_pattern(alias),work,re.I):matched[w['id']]=w;spans.append((m.start(),m.end()))
    # No wallet mentioned -> Cash default (confirm screen shows it);
    # mentioned-but-unavailable/ambiguous -> guided picker clarifies.
    wallet_id=default_cash(work,wallets,matched)
    if wallet_id is not None:d['wallet_id']=wallet_id
    for a,b in sorted(set(spans),reverse=True):work=work[:a]+' '*(b-a)+work[b:]
    for names in WALLET_NAMES.values():
        for alias in names:work=re.sub(token_pattern(alias),' ',work,flags=re.I)
    clear={'করলাম','হলো','হল','korlam','hoilo','holo','korsi','করেছি','খাবারে','food-e'}
    extra={'খাবারে':'Food','খাওয়ায়':'Food','খাওয়ায়':'Food','খাওয়াতে':'Food','খাওয়া':'Food','খাওয়া':'Food','খাওয়াদাওয়া':'Food','khawadawa':'Food','food-e':'Food','খাবার':'Food','বেতনের':'Salary','বেতন':'Salary','মায়ের':'Family','বাবার':'Family','মায়ের':'Family','বাবা':'Family'}
    tokens=[x.strip(' ,.') for x in work.split() if x.strip(' ,.')];found={extra.get(x.casefold(),aliases.get(x.casefold())) for x in tokens};found.discard(None)
    cats={'income':{'Salary','Freelance','Family','Business','Gift','Other'},'expense':{'Food','Transport','Education','Shopping','Bills','Health','Housing','Entertainment','Subscriptions','Other'}}
    found&=cats[kind]
    if len(found)==1:d['category']=next(iter(found))
    detail=' '.join(x for x in tokens if x.casefold() not in STOP and x not in clear)
    d['note']=detail
    if kind=='income' and detail:d['person']=detail
    return kind,d


def parse_transfer(text,wallets):
    text=unicodedata.normalize("NFC",text.translate(L.DIGITS)).strip()
    if not text or text.startswith("/"):return None
    if re.fullmatch(r"(?:transfer|ট্রান্সফার)\s+[\d,.]+\s+.+?\s+(?:to|থেকে)\s+.+",text,re.I):return None
    if not re.search(r"(?<!\S)(?:transfer|ট্রান্সফার|স্থানান্তর)(?!\S)",text,re.I):return None
    if "?" in text or re.search(r"(?<!\S)(?:na|not|will|future|না|হবে|dhar|ধার|loan|ferot|ফেরত)(?!\S)",text,re.I):raise L.Invalid("Clarify one completed transaction at a time.")
    work=re.sub(r"[;/।]+"," ",text);work=re.sub(r"৳(?=\d)"," ৳ ",work);work=re.sub(r"(?<=\d)(?:tk|taka|bdt|টাকা)(?!\w)",r" \g<0>",work,flags=re.I)
    if re.search(r"(?<!\w)[+-]\s*\d",work):raise L.Invalid("Use a positive amount without a sign.")
    nums=list(AMOUNT.finditer(work));d={"note":"Own wallet transfer"}
    if len(nums)>1:raise L.Invalid("More than one amount. Enter one transaction at a time.")
    if nums:
        m=nums[0];L.amount(m.group());d["amount"]=m.group();work=work[:m.start()]+" "+work[m.end():]
    if re.search(r"\d",work):raise L.Invalid("Unclear amount or date. Enter one explicit amount in BDT.")
    source=set();dest=set();all_wallets=set()
    for w in wallets:
        for alias in [w["name"],*WALLET_NAMES.get(L.person_key(w["name"]),[])]:
            for m in re.finditer(token_pattern(alias),work,re.I):
                all_wallets.add(w["id"]);before=work[:m.start()];after=work[m.end():];
                if re.match(r"\s+(?:theke|থেকে)(?!\S)",after,re.I) or re.search(r"(?<!\S)from\s+$",before,re.I):source.add(w["id"])
                if re.match(r"\s+(?:e|te|এ|তে)(?!\S)",after,re.I) or re.search(r"(?<!\S)to\s+$",before,re.I):dest.add(w["id"])
    if len(source)==1 and len(dest)==1 and source!=dest:
        d["wallet_id"]=next(iter(source));d["to_wallet"]=next(iter(dest))
    elif len(source)==1 and len(all_wallets)==2:
        d["wallet_id"]=next(iter(source));other=all_wallets-source
        if len(other)==1:d["to_wallet"]=next(iter(other))
    elif len(source)==1:d["wallet_id"]=next(iter(source))
    return "transfer",d
