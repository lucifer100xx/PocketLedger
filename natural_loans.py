"""Private deterministic natural-language loan drafts. No outside service, no posting."""
import re,unicodedata
import ledger as L

# Banglish/Bangla loan phrasing is word-order flexible: the verb phrase is
# recognised wherever it sits, and amount/person/wallet are picked up from
# whatever remains. First-person give/take/get = my action; third-person
# give/settle (ferot dilo/diche, mitiye dilo) means they repaid me = collect.
_LOAN=r"(?:dhar|dhor|loan|ধার|ঋণ|লোন)"
_GIVE1=r"(?:dilam|dilum|dichi|dici|disi|diyesi|diyechi|diyeci|দিলাম|দিয়েছি|দিয়েছি|দিছি|দিসি)"
_TAKE1=r"(?:nilam|nilum|nichi|nici|nisi|niyechi|niyeci|নিলাম|নিয়েছি|নিয়েছি|নিছি)"
_GIVE3=r"(?:dilo|diche|diyeche|diyese|দিল|দিলো|দিয়েছে|দিয়েছে|দিছে)"
_GET1=r"(?:pailam|pelam|paisi|paichi|peyechi|পেলাম|পাইলাম|পেয়েছি|পেয়েছি|পাইছি)"
_FEROT=r"(?:ferot|ferat|ফেরত|ফিরত)"
_SETTLE=r"(?:mitiye|mitia|porishodh|porisodh|shodh|মিটিয়ে|মিটিয়ে|পরিশোধ|শোধ)"
VERBS={
 "lend":[rf"{_LOAN}\s+(?:diye\s+)?{_GIVE1}",rf"{_GIVE1}\s+{_LOAN}",r"(?:lent|gave\s+a\s+loan|lend)"],
 "borrow":[rf"{_LOAN}\s+(?:kore\s+)?{_TAKE1}",rf"{_TAKE1}\s+{_LOAN}",r"(?:borrowed|borrow)"],
 "collect":[rf"{_LOAN}\s+(?:er\s+)?(?:tk\s+|taka\s+)?{_FEROT}\s+(?:diye\s+)?(?:{_GET1}|{_GIVE3})",
            rf"{_FEROT}\s+(?:diye\s+)?{_GET1}",rf"{_FEROT}\s+(?:diye\s+)?{_GIVE3}",
            rf"(?:{_LOAN}\s+(?:er\s+)?)?{_SETTLE}\s+(?:kore\s+)?(?:{_GIVE3}|korlo|করল|করলো)",
            r"(?:collected|collect|got\s+back|received\s+back)"],
 "repay":[rf"{_LOAN}\s+(?:er\s+)?(?:tk\s+|taka\s+)?{_FEROT}\s+(?:diye\s+)?{_GIVE1}",
          rf"{_FEROT}\s+(?:diye\s+)?{_GIVE1}",
          rf"(?:{_LOAN}\s+(?:er\s+)?)?{_SETTLE}\s+(?:kore\s+)?(?:{_GIVE1}|korlam|করলাম)",
          r"(?:repaid|repay|paid\s+back)"],
}
# Existing syntax remains supported through the old parser and confirmation code.
LEGACY=re.compile(r"^(?:(?:lend|collect|borrow|repay)|(?:dhar dilam|dhar nilam|ferot pelam|ferot dilam|ধার দিলাম|ধার নিলাম|ফেরত পেলাম|ফেরত দিলাম))\s+[\d,.]+\s+.+$",re.I)
CURRENCY=re.compile(r"(?<!\S)(?:tk|taka|bdt|টাকা|টাঃ|৳)(?!\S)",re.I)
AMOUNT=re.compile(r"(?<![\w.])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?(?![\w.])")
WALLET_NAMES={"cash":["cash","ক্যাশ","কেশ","হাতে","hate"],"bkash":["bkash","bikash","বিকাশ","বিকাশে","বিকাশের"],"nagad":["nagad","nogod","নগদ","নগদে"],"rocket":["rocket","রকেট","রকেটে"],"bank":["bank","ব্যাংক","ব্যাঙ্ক"]}
STOP={"i","ami","আমি","amake","আমাকে","amar","আমার","se","সে","tar","তার","ke","কে","theke","থেকে","to","from","via","wallet","kach","kache","kacher","কাছ","কাছে","কাছের","er","এর","dhar","dhor","ধার","ঋণ","loan","লোন","money","টাকা","tk","taka","bdt","a","the","of","for","diye","দিয়ে","দিয়ে","দিয়া","kore","করে","ferot","ferat","ফেরত","ফিরত","mitiye","mitia","porishodh","porisodh","shodh","মিটিয়ে","মিটিয়ে","পরিশোধ","শোধ","te","e","এ","আজ","aj","today"}

def token_pattern(s):return r"(?<!\S)"+re.escape(s)+r"(?!\S)"

def cash_wallet_id(wallets):
    """The user's Cash wallet id, or None when there is no single Cash wallet."""
    rows=[w for w in wallets if L.person_key(w['name'])=='cash']
    return rows[0]['id'] if len(rows)==1 else None

def wallet_mentioned(work,wallets):
    names=[w['name'] for w in wallets]+[a for aliases in WALLET_NAMES.values() for a in aliases]
    return any(re.search(token_pattern(a),work,re.I) for a in names)

def default_cash(work,wallets,matched):
    """Wallet not mentioned at all -> Cash (shown on the confirm screen).
    A mentioned-but-unavailable or ambiguous wallet stays unset so the
    guided picker clarifies instead of silently using Cash."""
    if len(matched)==1:return next(iter(matched))
    if not matched and not wallet_mentioned(work,wallets):return cash_wallet_id(wallets)
    return None

def parse(text,wallets):
    """Return (kind, initial draft fields), None for non-natural input, or Invalid.

    Missing amount/person are left unset (never invented): the guided form
    asks for them. Missing wallet defaults to Cash."""
    text=unicodedata.normalize('NFC',text.translate(L.DIGITS)).strip()
    if not text or text.startswith(('/', '+','-')):return None
    # Preserve explicit legacy shortcuts unless extra natural-language markers present.
    if LEGACY.fullmatch(text) and not re.search(r"(?<!\S)(?:tk|taka|bdt|টাকা|ke|theke|কাছ|থেকে)(?!\S)|কে\s|/",text,re.I):return None
    work=re.sub(r"[;:/!?।]+",' ',text);work=re.sub(r"(?<=\w)-(?=\w)",' ',work);work=re.sub(r"৳(?=\d)",' ৳ ',work);work=re.sub(r"(?<=\d)(?:tk|taka|bdt|টাকা)(?!\w)",r" \g<0>",work,flags=re.I);work=re.sub(r"(?<!\w)(?:tk|taka)(?=\d)",r"\g<0> ",work,flags=re.I);work=' '.join(work.split())
    matches=[]
    for kind,patterns in VERBS.items():
        for pat in patterns:
            matches.extend((kind,m.start(),m.end()) for m in re.finditer(r"(?<!\S)(?:"+pat+r")(?!\S)",work,re.I))
    if not matches:return None
    # Overlapping patterns (e.g. 'loan ferot pelam' also contains 'ferot pelam',
    # 'mitiye dilam loan' also contains 'dilam loan') describe one action;
    # keep the longest span, drop anything overlapping it. Separate,
    # non-overlapping actions still error below.
    kept=[]
    for m in sorted(matches,key=lambda x:-(x[2]-x[1])):
        if not any(m[1]<k[2] and k[1]<m[2] for k in kept):kept.append(m)
    matches=kept
    if '?' in text or re.search(r"(?<!\S)(?:na|not|don't|didn't|nai|will|would|if|না|নাই|নেই|হবে|dib[oae]|nib[oae])(?!\S)",work,re.I):raise L.Invalid("This does not sound like a completed loan entry. Use the menu to clarify.")
    kinds={m[0] for m in matches}
    if len(kinds)!=1 or len(matches)!=1:raise L.Invalid("More than one loan action. Record one at a time.")
    kind,start,end=matches[0];work=work[:start]+' '+work[end:];initial={"note":""}
    if kind in {"lend","borrow"}:initial["loan_due"]=None
    # Dates/decimal errors and multiple amounts must never silently pick a number.
    if re.search(r'(?<!\w)[+-]\s*\d',work):raise L.Invalid("Use a positive amount without a sign.")
    nums=list(AMOUNT.finditer(work))
    if len(nums)>1:raise L.Invalid("More than one amount. Enter one loan at a time.")
    if nums:
        m=nums[0];a=m.group();L.amount(a);initial['amount']=a;work=work[:m.start()]+' '+work[m.end():]
    if re.search(r"\d",work):raise L.Invalid("Unclear amount or date. Enter one explicit amount in BDT.")
    work=CURRENCY.sub(' ',work)
    # Resolve wallet names only from this user's actual wallets. No wallet
    # mentioned -> Cash default; multiple/unavailable -> picker clarifies.
    matched={};spans=[]
    for w in wallets:
        name=L.person_key(w['name']);aliases=[w['name'],*WALLET_NAMES.get(name,[])]
        for alias in aliases:
            for m in re.finditer(token_pattern(alias),work,re.I):matched[w['id']]=w;spans.append((m.start(),m.end()))
    wallet_id=default_cash(work,wallets,matched)
    if wallet_id is not None:initial['wallet_id']=wallet_id
    for span in sorted(set(spans),reverse=True):work=work[:span[0]]+' '*(span[1]-span[0])+work[span[1]:]
    # Wallet words for unavailable wallets should not become someone's name.
    for aliases in WALLET_NAMES.values():
        for alias in aliases:work=re.sub(token_pattern(alias),' ',work,flags=re.I)
    tokens=[x.strip(' ,.') for x in work.split()];person=[]
    for i,x in enumerate(tokens):
        if not x or x.casefold() in STOP:continue
        # Strip an explicit attached Bengali object/genitive marker only.
        if len(x)>3 and x.endswith('কে'):x=x[:-2]
        elif len(x)>4 and x.endswith('ের'):x=x[:-2]
        elif len(x)>3 and x.endswith('র') and 'কাছ থেকে' in text:x=x[:-1]
        # Attached Banglish genitive before theke/kache: 'rohaner theke'.
        elif len(x)>4 and x.casefold().endswith('er') and i+1<len(tokens) and tokens[i+1].casefold() in {'theke','kache','kach'}:x=x[:-2]
        if x and x.casefold() not in STOP:person.append(x)
    if person:
        initial['person']=L.clean(' '.join(person),100,True)
    return kind,initial
