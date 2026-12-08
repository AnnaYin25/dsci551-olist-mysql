"""Connections and evidence serialization for the isolated local demo."""
import json
import os
from pathlib import Path
from datetime import date, datetime, timezone
from decimal import Decimal
import pymysql

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
RUNTIME = ROOT / '.runtime'
EVIDENCE = ROOT / 'evidence'
SOCKET = Path('/private/tmp') / f'olist551-{os.getuid()}' / 'mysql.sock'
DATABASE = 'olist_demo'
TABLES = ('CustomerRecords','Products','Sellers','Orders','OrderItems','Payments')

# Portable mode: point the project at any MySQL 8.x server you control (any OS) with environment
# variables, e.g. OLIST_DB_HOST=127.0.0.1 OLIST_DB_USER=root OLIST_DB_PASSWORD=... (or OLIST_DB_SOCKET).
# Without them, the project uses its own isolated Apple Silicon server under .runtime (see manage.py).
EXTERNAL = {k: os.environ[f'OLIST_DB_{k.upper()}'] for k in ('host','port','user','password','socket')
            if os.environ.get(f'OLIST_DB_{k.upper()}')}

def connect(database=DATABASE, reader=False):
    if EXTERNAL:
        # Reader mode reuses the supplied account; grant it only what the step needs.
        kw = {'unix_socket': EXTERNAL['socket']} if 'socket' in EXTERNAL else \
             {'host': EXTERNAL.get('host', '127.0.0.1'), 'port': int(EXTERNAL.get('port', 3306))}
        return pymysql.connect(**kw, user=EXTERNAL.get('user', 'root'), password=EXTERNAL.get('password', ''),
                               database=database, charset='utf8mb4', autocommit=True,
                               cursorclass=pymysql.cursors.DictCursor)
    conn = pymysql.connect(unix_socket=str(SOCKET), user='olist_reader' if reader else 'root',
                           database=database, charset='utf8mb4', autocommit=True,
                           cursorclass=pymysql.cursors.DictCursor)
    with conn.cursor() as cur:
        cur.execute("SELECT @@datadir AS datadir")
        actual = Path(cur.fetchone()["datadir"]).resolve()
    if actual != (RUNTIME / "data").resolve():
        conn.close()
        raise RuntimeError("Socket belongs to a different project database; refusing access.")
    return conn

def query(conn, sql, args=()):
    with conn.cursor() as c:
        c.execute(sql,args)
        return c.fetchall()

def scalar(conn, sql, args=()):
    rows=query(conn,sql,args)
    return next(iter(rows[0].values()))

def json_default(v):
    if isinstance(v,(date,datetime)): return v.isoformat(sep=' ') if isinstance(v,datetime) else v.isoformat()
    if isinstance(v,Decimal): return format(v,'.2f')
    if isinstance(v,Path): return str(v)
    raise TypeError(type(v).__name__)

def save_json(path, obj):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix(path.suffix+'.tmp')
    temp.write_text(json.dumps(obj,default=json_default,ensure_ascii=False,indent=2)+'\n')
    temp.replace(path)

def utc_now(): return datetime.now(timezone.utc).isoformat()
