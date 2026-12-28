"""Storage layer: local SQLite for development/tests, Supabase Postgres
(via PostgREST with the service-role key) in production.

Production is selected when SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are
set. Tables live in the public schema with a ``pocketledger_`` prefix, RLS
enabled and no anon policies, so only the server (service role) can reach
them. See supabase/migrations/ for the schema.
"""
import json, os, sqlite3, time, urllib.error, urllib.parse, urllib.request
from contextlib import contextmanager
from pathlib import Path

TABLES = {"users", "sessions", "links", "wallets", "entries", "budgets",
          "goals", "recurring", "bot_state", "notifications", "audit", "rate_limits", "telegram_loan_drafts", "telegram_ui", "receipts"}


class Conflict(Exception):
    """Unique-constraint violation on either backend."""


class StoreError(Exception):
    pass


def _check_table(table):
    if table not in TABLES:
        raise StoreError(f"Unknown table {table!r}")
    return table


def supabase_configured():
    return bool(os.getenv("SUPABASE_URL") and os.getenv("SUPABASE_SERVICE_ROLE_KEY"))


# ---------------------------------------------------------------- SQLite
class SqliteStore:
    def __init__(self, path):
        self.path = path
        self.conn = sqlite3.connect(path, timeout=15, isolation_level=None)
        self.conn.row_factory = sqlite3.Row

    def _where(self, filters):
        clauses, params = [], []
        ops = {"eq": "=", "neq": "!=", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
        for col, op, val in filters or []:
            if op in ops:
                clauses.append(f"{col}{ops[op]}?")
                params.append(val)
            elif op == "is":
                clauses.append(f"{col} IS NULL" if val is None else f"{col} IS NOT NULL")
            elif op == "ilike_exact":
                clauses.append(f"lower({col})=lower(?)")
                params.append(val)
            elif op == "in":
                clauses.append(f"{col} IN ({','.join('?' * len(val))})")
                params.extend(val)
            else:
                raise StoreError(f"Unknown operator {op}")
        return (" WHERE " + " AND ".join(clauses)) if clauses else "", params

    def select(self, table, filters=None, order=None, limit=None, columns=None):
        _check_table(table)
        where, params = self._where(filters)
        sql = f"SELECT {','.join(columns) if columns else '*'} FROM {table}{where}"
        if order:
            sql += " ORDER BY " + ",".join(
                f"{c} {'DESC' if d else 'ASC'}" for c, d in order)
        if limit:
            sql += f" LIMIT {int(limit)}"
        return [dict(r) for r in self.conn.execute(sql, params)]

    def insert(self, table, row):
        _check_table(table)
        cols = list(row)
        sql = (f"INSERT INTO {table}({','.join(cols)}) "
               f"VALUES({','.join('?' * len(cols))})")
        try:
            cur = self.conn.execute(sql, [row[c] for c in cols])
        except sqlite3.IntegrityError as e:
            raise Conflict(str(e))
        if "id" in row or table in ("sessions", "links", "bot_state", "notifications", "receipts"):
            return dict(row)
        got = self.select(table, [("id", "eq", cur.lastrowid)])
        return got[0] if got else {**row, "id": cur.lastrowid}

    def insert_ignore(self, table, row):
        try:
            self.insert(table, row)
            return True
        except Conflict:
            return False

    def upsert(self, table, row, conflict_cols):
        _check_table(table)
        cols = list(row)
        updates = ",".join(f"{c}=excluded.{c}" for c in cols if c not in conflict_cols)
        sql = (f"INSERT INTO {table}({','.join(cols)}) VALUES({','.join('?' * len(cols))}) "
               f"ON CONFLICT({','.join(conflict_cols)}) DO UPDATE SET {updates}")
        try:
            self.conn.execute(sql, [row[c] for c in cols])
        except sqlite3.IntegrityError as e:
            raise Conflict(str(e))
        return self.select(table, [(c, "eq", row[c]) for c in conflict_cols])[0]

    def update(self, table, filters, row):
        _check_table(table)
        where, params = self._where(filters)
        sets = ",".join(f"{c}=?" for c in row)
        try:
            cur = self.conn.execute(f"UPDATE {table} SET {sets}{where}",
                                    [row[c] for c in row] + params)
        except sqlite3.IntegrityError as e:
            raise Conflict(str(e))
        # Filters may no longer match after the update (e.g. deleted=0),
        # so report the affected count like PostgREST's representation.
        return [{"_updated": cur.rowcount}] if cur.rowcount else []

    def delete(self, table, filters):
        _check_table(table)
        rows = self.select(table, filters)
        where, params = self._where(filters)
        self.conn.execute(f"DELETE FROM {table}{where}", params)
        return rows

    def close(self):
        self.conn.close()


SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE,password TEXT NOT NULL, telegram_id INTEGER UNIQUE, theme TEXT DEFAULT 'pocketbook', default_wallet INTEGER, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS links(code TEXT PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS wallets(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,name TEXT NOT NULL COLLATE NOCASE,kind TEXT NOT NULL,opening INTEGER NOT NULL DEFAULT 0, UNIQUE(user_id,name), UNIQUE(user_id,id));
CREATE TABLE IF NOT EXISTS entries(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,kind TEXT NOT NULL,amount INTEGER NOT NULL CHECK(amount>0),wallet_id INTEGER NOT NULL,to_wallet INTEGER,category TEXT NOT NULL,note TEXT NOT NULL,person TEXT NOT NULL DEFAULT '',day TEXT NOT NULL,source TEXT NOT NULL,created TEXT NOT NULL,deleted INTEGER NOT NULL DEFAULT 0,ref TEXT, UNIQUE(user_id,ref), FOREIGN KEY(user_id,wallet_id) REFERENCES wallets(user_id,id),FOREIGN KEY(user_id,to_wallet) REFERENCES wallets(user_id,id));
CREATE INDEX IF NOT EXISTS entries_user_day ON entries(user_id,day,deleted);
CREATE UNIQUE INDEX IF NOT EXISTS entries_user_id ON entries(user_id,id);
CREATE TABLE IF NOT EXISTS receipts(user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,entry_id INTEGER NOT NULL, mime TEXT NOT NULL, bytes INTEGER NOT NULL, sha256 TEXT NOT NULL, data TEXT NOT NULL, created TEXT NOT NULL,PRIMARY KEY(user_id,entry_id),FOREIGN KEY(user_id,entry_id) REFERENCES entries(user_id,id) ON DELETE CASCADE);
CREATE TRIGGER IF NOT EXISTS remove_receipt_on_entry_delete AFTER UPDATE OF deleted ON entries WHEN NEW.deleted=1 BEGIN DELETE FROM receipts WHERE user_id=NEW.user_id AND entry_id=NEW.id; END;
CREATE TABLE IF NOT EXISTS budgets(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,category TEXT NOT NULL,period TEXT NOT NULL,limit_amount INTEGER NOT NULL,UNIQUE(user_id,category,period));
CREATE TABLE IF NOT EXISTS goals(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,name TEXT NOT NULL,target INTEGER NOT NULL,saved INTEGER NOT NULL DEFAULT 0,due TEXT);
CREATE TABLE IF NOT EXISTS recurring(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,name TEXT NOT NULL,kind TEXT NOT NULL,amount INTEGER NOT NULL,wallet_id INTEGER NOT NULL,category TEXT NOT NULL,due TEXT NOT NULL,interval TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 1,FOREIGN KEY(user_id,wallet_id) REFERENCES wallets(user_id,id));
CREATE TABLE IF NOT EXISTS bot_state(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notifications(user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,key TEXT NOT NULL,PRIMARY KEY(user_id,key));
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,action TEXT NOT NULL,entry_id INTEGER,created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS telegram_loan_drafts(
 id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 ref TEXT NOT NULL, code TEXT NOT NULL, telegram_id INTEGER NOT NULL, linked_at INTEGER NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('lend','collect','borrow','repay')),
 amount INTEGER NOT NULL CHECK(amount>0),wallet_id INTEGER NOT NULL,
 person TEXT NOT NULL,day TEXT NOT NULL,loan_due TEXT,
 created INTEGER NOT NULL,expires INTEGER NOT NULL,
 status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','confirmed','cancelled','expired')),
 entry_id INTEGER,UNIQUE(user_id,ref),UNIQUE(user_id,code),
 FOREIGN KEY(user_id,wallet_id) REFERENCES wallets(user_id,id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS telegram_loan_drafts_user_created ON telegram_loan_drafts(user_id,created);
CREATE TABLE IF NOT EXISTS telegram_ui(
 user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
 telegram_id INTEGER NOT NULL,linked_at INTEGER NOT NULL,token TEXT NOT NULL,version INTEGER NOT NULL,
 stage TEXT NOT NULL,state TEXT NOT NULL,expires INTEGER NOT NULL
);
"""


# --------------------------------------------------------------- Supabase
class SupabaseStore:
    def __init__(self):
        self.base = os.environ["SUPABASE_URL"].rstrip("/") + "/rest/v1"
        self.key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]

    def _physical(self, table):
        return "pocketledger_" + _check_table(table)

    def _filter_params(self, filters):
        params = []
        for col, op, val in filters or []:
            if op == "is":
                params.append((col, "is.null" if val is None else "not.is.null"))
            elif op == "ilike_exact":
                esc = str(val).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                params.append((col, f"ilike.{esc}"))
            elif op == "in":
                params.append((col, "in.(" + ",".join(str(v) for v in val) + ")"))
            elif op in ("eq", "neq", "gt", "gte", "lt", "lte"):
                params.append((col, f"{op}.{val}"))
            else:
                raise StoreError(f"Unknown operator {op}")
        return params

    def _request(self, method, table, params=None, body=None, prefer=None, rpc=False, count=False):
        rpcs = {"public_ready", "rate", "create_account", "new_link", "claim_link", "confirm_link", "unlink", "reset_password", "undo_telegram", "issue_session", "stage_loan", "confirm_loan", "cancel_loan", "ui_put", "ui_commit", "ui_manage", "ui_plan", "ui_recurring", "schedule_claim", "receipt_save"}
        if rpc and table not in rpcs: raise StoreError("Unknown RPC.")
        url = f"{self.base}/rpc/pocketledger_{table}" if rpc else f"{self.base}/{self._physical(table)}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {"apikey": self.key, "Authorization": f"Bearer {self.key}",
                   "Content-Type": "application/json",
                   "User-Agent": "PocketLedger/1.0"}
        if count:headers["Prefer"]="count=exact"
        elif prefer:headers["Prefer"]=prefer
        data = json.dumps(body).encode() if body is not None else None
        # Retry transient disconnects on idempotent methods only; a retried
        # POST insert could duplicate or falsely conflict.
        attempts = 3 if method in ("GET", "PATCH", "DELETE") else 1
        for attempt in range(attempts):
            req = urllib.request.Request(url, method=method, headers=headers, data=data)
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    raw=r.read();value=json.loads(raw) if raw else []
                    if count:
                        total=r.headers.get("Content-Range","").rsplit("/",1)[-1]
                        return value,int(total) if total.isdigit() else None
                    return value
            except urllib.error.HTTPError as e:
                detail = e.read().decode(errors="replace")[:500]
                if e.code == 409 or "23505" in detail:
                    raise Conflict(detail)
                raise StoreError(f"Supabase {method} {table} failed ({e.code}): {detail}")
            except OSError as e:
                if attempt == attempts - 1:
                    raise StoreError(f"Supabase unreachable: {e}")
                time.sleep(0.4 * (attempt + 1))

    def rpc(self, name, body):
        return self._request('POST', name, body=body, rpc=True)

    def select(self, table, filters=None, order=None, limit=None, columns=None):
        params = [("select", ",".join(columns) if columns else "*")] + self._filter_params(filters)
        if order:
            params.append(("order", ",".join(
                f"{c}.{'desc' if d else 'asc'}" for c, d in order)))
        if limit:
            params.append(("limit", str(int(limit))))
            return self._request("GET", table, params)
        primary = {"sessions": "token", "links": "code", "bot_state": "key", "notifications": "user_id,key", "rate_limits": "key", "telegram_ui": "user_id", "receipts": "user_id,entry_id"}.get(table, "id")
        ordered = [c for c, _ in order or []]
        sort = ",".join(f"{c}.{'desc' if d else 'asc'}" for c,d in order or [])
        extra = ",".join(c+".asc" for c in primary.split(",") if c not in ordered)
        params = [(k,v) for k,v in params if k!="order"]+[("order", ",".join(x for x in (sort,extra) if x))]
        rows=[]; offset=0; total=None
        while True:
            request_params=params+[("limit","500"),("offset",str(offset))]
            if offset==0:batch,total=self._request("GET",table,request_params,count=True)
            else:batch=self._request("GET",table,request_params)
            rows.extend(batch);offset+=len(batch)
            if not batch or (total is not None and offset>=total):return rows
            if offset>=100000:raise StoreError("Result too large; refusing an incomplete financial balance.")

    def insert(self, table, row):
        rows = self._request("POST", table, body=row,
                             prefer="return=representation")
        return rows[0] if rows else dict(row)

    def insert_ignore(self, table, row):
        try:
            self.insert(table, row)
            return True
        except Conflict:
            return False

    def upsert(self, table, row, conflict_cols):
        rows = self._request(
            "POST", table,
            params=[("on_conflict", ",".join(conflict_cols))],
            body=row, prefer="resolution=merge-duplicates,return=representation")
        return rows[0] if rows else dict(row)

    def update(self, table, filters, row):
        return self._request("PATCH", table, self._filter_params(filters),
                             body=row, prefer="return=representation")

    def delete(self, table, filters):
        return self._request("DELETE", table, self._filter_params(filters),
                             prefer="return=representation")

    def close(self):
        pass


@contextmanager
def connect(sqlite_path, write=False):
    if supabase_configured():
        # PostgREST has no multi-statement transaction; operations run
        # sequentially and unique constraints guard the critical races
        # (entry refs, usernames, wallet names).
        store = SupabaseStore()
        yield store
        return
    Path(sqlite_path).parent.mkdir(parents=True, exist_ok=True)
    store = SqliteStore(sqlite_path)
    store.conn.execute("PRAGMA foreign_keys=ON")
    store.conn.execute("PRAGMA busy_timeout=15000")
    try:
        if write:
            store.conn.execute("BEGIN IMMEDIATE")
        yield store
        if write:
            store.conn.commit()
    except Exception:
        if write:
            store.conn.rollback()
        raise
    finally:
        store.close()


def init(sqlite_path):
    if supabase_configured():
        # Schema is applied by migration, not at runtime. Verify it answers.
        SupabaseStore().select("users", limit=1)
        return
    Path(sqlite_path).parent.mkdir(parents=True, exist_ok=True)
    store = SqliteStore(sqlite_path)
    try:
        store.conn.execute("PRAGMA journal_mode=WAL")
        store.conn.executescript(SQLITE_SCHEMA)
        store.conn.execute("BEGIN IMMEDIATE")
        try:
            for table, col, definition in (
                ("users","recovery_hash","TEXT"), ("users","telegram_linked_at","INTEGER NOT NULL DEFAULT 0"),
                ("links","claimed_telegram_id","INTEGER"),("links","confirmation_hash","TEXT"),
                ("entries","loan_due","TEXT"),("users","loan_reminders","INTEGER NOT NULL DEFAULT 0"),("users","telegram_ui_version","INTEGER NOT NULL DEFAULT 1"),("users","telegram_management_version","INTEGER NOT NULL DEFAULT 1"),("users","telegram_schedule","TEXT NOT NULL DEFAULT '{}'"),("users","telegram_locale","TEXT NOT NULL DEFAULT 'en' CHECK(telegram_locale IN ('en','bn'))")):
                have = {r[1] for r in store.conn.execute("PRAGMA table_info("+table+")")}
                if col not in have: store.conn.execute("ALTER TABLE "+table+" ADD COLUMN "+col+" "+definition)
            store.conn.execute("""CREATE TRIGGER IF NOT EXISTS cancel_unlinked_loan_drafts
                AFTER UPDATE OF telegram_id,telegram_linked_at ON users
                WHEN OLD.telegram_id IS NOT NEW.telegram_id OR OLD.telegram_linked_at<>NEW.telegram_linked_at
                BEGIN
                  UPDATE telegram_loan_drafts SET status='cancelled' WHERE user_id=NEW.id AND status='pending';
                  UPDATE users SET loan_reminders=0 WHERE id=NEW.id;
                END""")
            store.conn.execute("""CREATE TRIGGER IF NOT EXISTS cancel_unlinked_ui
                AFTER UPDATE OF telegram_id,telegram_linked_at ON users
                WHEN OLD.telegram_id IS NOT NEW.telegram_id OR OLD.telegram_linked_at<>NEW.telegram_linked_at
                BEGIN DELETE FROM telegram_ui WHERE user_id=NEW.id; END""")
            store.conn.execute("""CREATE TRIGGER IF NOT EXISTS reset_unlinked_schedule
                AFTER UPDATE OF telegram_id,telegram_linked_at ON users
                WHEN OLD.telegram_id IS NOT NEW.telegram_id OR OLD.telegram_linked_at<>NEW.telegram_linked_at
                BEGIN UPDATE users SET telegram_schedule='{}' WHERE id=NEW.id; END""")
            # Only incomplete duplicate link tokens need cleanup; never delete user entries.
            store.conn.execute("DELETE FROM links WHERE rowid NOT IN (SELECT max(rowid) FROM links GROUP BY user_id)")
            store.conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS link_one_per_user ON links(user_id)")
            store.conn.execute("CREATE TABLE IF NOT EXISTS rate_limits(key TEXT PRIMARY KEY,attempts INTEGER NOT NULL,expires INTEGER NOT NULL)")
            store.conn.commit()
        except Exception:
            store.conn.rollback();raise
    finally:
        store.close()
