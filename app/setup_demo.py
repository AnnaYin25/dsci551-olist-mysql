"""Rebuild the project-local runtime on Apple Silicon macOS; no system database changes."""
import argparse
import hashlib
import os
import platform
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parent
NAME='mysql-8.4.7-macos15-arm64.tar.gz'
MD5='1382f2d2c54c1a7c8389b61d1241fea9'
URL='https://cdn.mysql.com/archives/mysql-8.4/'+NAME

def setup():
    if platform.system()!='Darwin' or platform.machine()!='arm64':
        raise SystemExit('This local launcher targets Apple Silicon macOS. Use a MySQL 8.4 distribution for your OS and adapt manage.py/db.py as described in README.')
    env=ROOT/'.venv';py=env/'bin/python'
    if not py.exists():
        candidate=Path('/opt/anaconda3/bin/python')
        subprocess.run([str(candidate) if candidate.exists() else sys.executable,'-m','venv','--system-site-packages',str(env)],check=True)
    subprocess.run([str(py),'-m','pip','install','-r',str(ROOT/'requirements.txt')],check=True)
    download=ROOT/'.downloads';runtime=ROOT/'.runtime'
    download.mkdir(exist_ok=True);runtime.mkdir(exist_ok=True)
    archive=download/NAME
    if not archive.exists():
        print('Downloading official MySQL 8.4.7…',flush=True)
        urllib.request.urlretrieve(URL,archive)
    if hashlib.md5(archive.read_bytes()).hexdigest()!=MD5: raise SystemExit('MySQL checksum mismatch; remove only the failed archive and download again.')
    if not (runtime/NAME.removesuffix('.tar.gz')).exists():
        with tarfile.open(archive) as tf:
            for member in tf.getmembers():
                if not (runtime/member.name).resolve().is_relative_to(runtime.resolve()): raise ValueError('Unsafe archive path')
                if member.issym() or member.islnk():
                    link=(runtime/member.name).parent/member.linkname
                    if not link.resolve().is_relative_to(runtime.resolve()): raise ValueError('Unsafe archive link')
            tf.extractall(runtime)
    subprocess.run([str(py),str(ROOT/'manage.py'),'start'],check=True)
    # Fail closed if a database exists: audit instead of reloading or replacing it.
    code='from db import connect,query; c=connect(None); print(int(bool(query(c,"SHOW DATABASES LIKE \'olist_demo\'"))))'
    present=subprocess.check_output([str(py),'-c',code],cwd=ROOT,text=True).strip()=='1'
    subprocess.run([str(py),str(ROOT/'loader.py')]+(['--audit-existing'] if present else []),check=True)
    subprocess.run([str(py),str(ROOT/'verify.py')],check=True)
    print('Runtime and database verified. Launch start_demo.command.')

if __name__=='__main__': setup()
