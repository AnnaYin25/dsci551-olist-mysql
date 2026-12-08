"""Start/stop a project-only MySQL 8.4 server, never the system instance."""
import argparse
import hashlib
import os
import subprocess
import time
from pathlib import Path
from db import ROOT,RUNTIME,SOCKET,connect,query
BASE=RUNTIME/'mysql-8.4.7-macos15-arm64'
DATA=RUNTIME/'data'
LOG=RUNTIME/'mysql.log'

def start():
    if not BASE.exists(): raise SystemExit('MySQL archive must be extracted into .runtime first. See README.')
    RUNTIME.mkdir(exist_ok=True)
    SOCKET.parent.mkdir(exist_ok=True,mode=0o700)
    os.chmod(SOCKET.parent,0o700)
    try:
        with connect(None) as c:
            identity=query(c,'SELECT @@datadir AS data, VERSION() AS version')[0]
            if Path(identity['data']).resolve()!=DATA.resolve(): raise RuntimeError('Socket belongs to another instance')
            print('Already running:',identity['version']); return
    except OSError: pass
    except Exception as e:
        if e.__class__.__name__!='OperationalError': raise
    if not (DATA/"mysql.ibd").exists():
        if DATA.exists() and any(DATA.iterdir()): raise RuntimeError("Uninitialized nonempty data directory; inspect it before retrying.")
        subprocess.run([str(BASE/'bin/mysqld'),'--no-defaults','--initialize-insecure',f'--basedir={BASE}',f'--datadir={DATA}',f'--log-error={LOG}'],check=True)
    command=[str(BASE/'bin/mysqld'),'--no-defaults',f'--basedir={BASE}',f'--datadir={DATA}',f'--socket={SOCKET}',
             f'--pid-file={RUNTIME/"mysql.pid"}',f'--log-error={LOG}','--skip-networking','--mysqlx=OFF',
             '--innodb-buffer-pool-size=268435456','--innodb-dedicated-server=OFF','--skip-log-bin',
             '--character-set-server=utf8mb4','--collation-server=utf8mb4_0900_ai_ci',
             '--sql-mode=STRICT_TRANS_TABLES,ONLY_FULL_GROUP_BY,NO_ZERO_DATE,NO_ZERO_IN_DATE,ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION']
    with (RUNTIME/'launcher.log').open('ab') as out:
        subprocess.Popen(command,stdout=out,stderr=out,start_new_session=True)
    for _ in range(100):
        try:
            with connect(None) as c:
                print('Started',query(c,'SELECT VERSION() AS version')[0]); return
        except Exception: time.sleep(.2)
    raise SystemExit(LOG.read_text()[-6000:])

def stop():
    with connect(None) as c:
        identity=query(c,'SELECT @@datadir AS data')[0]
        if Path(identity['data']).resolve()!=DATA.resolve(): raise RuntimeError('Refusing to stop another server')
        query(c,'SHUTDOWN')
    print('Project database stopped')

if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('action',choices=['start','stop','status']);a=p.parse_args()
    if a.action=='start': start()
    elif a.action=='stop': stop()
    else:
        with connect(None) as c: print(query(c,'SELECT VERSION() AS version, @@datadir AS datadir'))
