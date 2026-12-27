"""Private deterministic natural-language loan drafts. No outside service, no posting."""
import re,unicodedata
import ledger as L

VERBS={
 "lend":[r"(?:dhar|dhor|loan|ধার|ঋণ|লোন)\s+(?:diye\s+)?(?:dilam|dilum|dichi|diyesi|diyechi|দিলাম|দিয়েছি|দিয়েছি)",r"(?:dilam|dichi|diyechi)\s+(?:loan|dhar)",r"(?:lent|gave\s+a\s+loan|lend)"],
 "borrow":[r"(?:dhar|dhor|loan|ধার|ঋণ|লোন)\s+(?:nilam|nilum|nici|niyechi|নিলাম|নিয়েছি|নিয়েছি)",r"(?:nilam|nici|niyechi)\s+(?:loan|dhar)",r"(?:borrowed|borrow)"],
 "collect":[r"(?:loan|dhar)\s+(?:ferot|ferat|back)\s+(?:pailam|pelam|paisi|পেলাম|পেয়েছি)",r"(?:ferot|ferat|ফেরত|ফিরত)\s+(?:pailam|pelam|paisi|পেলাম|পাইলাম|পেয়েছি|পেয়েছি)",r"(?:collected|collect|got\s+back|received\s+back)"],
 "repay":[r"(?:loan|dhar)\s+(?:ferot|ferat|back)\s+(?:dilam|dilum|dichi|diyechi|দিলাম|দিয়েছি)",r"(?:loan|dhar)\s+(?:porishodh|porisodh)\s+(?:korlam|dilam)",r"(?:ferot|ferat|ফেরত|ফিরত)\s+(?:dilam|dilum|dichi|দিলাম|দিয়েছি|দিয়েছি)",r"(?:repaid|repay|paid\s+back)"],
}
# Existing syntax remains supported through the old parser and confirmation code.
LEGACY=re.compile(r"^(?:(?:lend|collect|borrow|repay)|(?:dhar dilam|dhar nilam|ferot pelam|ferot dilam|ধার দিলাম|ধার নিলাম|ফেরত পেলাম|ফেরত দিলাম))\s+[\d,.]+\s+.+$",re.I)
CURRENCY=re.compile(r"(?<!\S)(?:tk|taka|bdt|টাকা|টাঃ|৳)(?!\S)",re.I)
AMOUNT=re.compile(r"(?<![\w.])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?(?![\w.])")
WALLET_NAMES={"cash":["cash","ক্যাশ","কেশ","হাতে"],"bkash":["bkash","বিকাশ","বিকাশে","বিকাশের"],"nagad":["nagad","নগদ","নগদে"],"rocket":["rocket","রকেট","রকেটে"],"bank":["bank","ব্যাংক","ব্যাঙ্ক"]}
STOP={"i","ami","আমি","amake","আমাকে","ke","কে","theke","থেকে","to","from","via","wallet","kache","kacher","কাছ","কাছে","কাছের","er","এর","dhar","ধার","ঋণ","loan","লোন","money","টাকা","tk","taka","bdt","a","the","of","for","diye","দিয়ে","দিয়ে","দিয়া","te","e","এ","আজ","aj","today"}

def token_pattern(s):return r"(?<!\S)"+re.escape(s)+r"(?!\S)"

def parse(text,wallets):
    """Return (kind, initial draft fields), None for non-natural input, or Invalid."""
    text=unicodedata.normalize('NFC',text.translate(L.DIGITS)).strip()
    if not text or text.startswith(('/', '+','-')):return None
    # Preserve explicit legacy shortcuts unless extra natural-language markers present.
    if LEGACY.fullmatch(text) and not re.search(r"(?<!\S)(?:tk|taka|bdt|টাকা|ke|theke|কাছ|থেকে)(?!\S)|কে\s|/",text,re.I):return None
    work=re.sub(r"[;:/!?।]+",' ',text);work=re.sub(r"৳(?=\d)",' ৳ ',work);work=re.sub(r"(?<=\d)(?:tk|taka|bdt|টাকা)(?!\w)",r" \g<0>",work,flags=re.I);work=' '.join(work.split())
    matches=[]
    for kind,patterns in VERBS.items():
        for pat in patterns:
            matches.extend((kind,m.start(),m.end()) for m in re.finditer(r"(?<!\S)(?:"+pat+r")(?!\S)",work,re.I))
    if not matches:return None
    # Overlapping patterns (e.g. 'loan ferot pelam' also contains 'ferot pelam')
    # describe one action; keep the longest span, drop contained ones.
    kept=[]
    for m in sorted(matches,key=lambda x:-(x[2]-x[1])):
        if not any(m[1]>=k[1] and m[2]<=k[2] for k in kept):kept.append(m)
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
    # Resolve wallet names only from this user's actual wallets. Multiple matches
    # deliberately leave wallet unset and let the guided picker clarify.
    matched={};spans=[]
    for w in wallets:
        name=L.person_key(w['name']);aliases=[w['name'],*WALLET_NAMES.get(name,[])]
        for alias in aliases:
            for m in re.finditer(token_pattern(alias),work,re.I):matched[w['id']]=w;spans.append((m.start(),m.end()))
    for span in sorted(set(spans),reverse=True):work=work[:span[0]]+' '*(span[1]-span[0])+work[span[1]:]
    if len(matched)==1:initial['wallet_id']=next(iter(matched))
    # Wallet words for unavailable wallets should not become someone's name.
    for aliases in WALLET_NAMES.values():
        for alias in aliases:work=re.sub(token_pattern(alias),' ',work,flags=re.I)
    tokens=[x.strip(' ,.') for x in work.split()];person=[]
    for x in tokens:
        if not x or x.casefold() in STOP:continue
        # Strip an explicit attached Bengali object/genitive marker only.
        if len(x)>3 and x.endswith('কে'):x=x[:-2]
        elif len(x)>4 and x.endswith('ের'):x=x[:-2]
        elif len(x)>3 and x.endswith('র') and 'কাছ থেকে' in text:x=x[:-1]
        if x:person.append(x)
    if person:
        initial['person']=L.clean(' '.join(person),100,True)
    return kind,initial
