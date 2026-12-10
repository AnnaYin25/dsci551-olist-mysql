"""B+ tree shape of every index in the app layout: rows, leaf pages, total pages and height.

Page counts come from mysql.innodb_index_stats (persistent statistics, 16 KiB pages).
The height is read from the index root page itself: INFORMATION_SCHEMA.INNODB_INDEXES gives the
root page number, and the PAGE_LEVEL field of that page (byte offset 64) is the level of the root;
leaves are level 0, so height = PAGE_LEVEL + 1. FLUSH TABLES ... FOR EXPORT writes the table's
dirty pages to its .ibd file first, and UNLOCK TABLES releases it again. Read-only otherwise.
"""
from datetime import datetime, timezone
from pathlib import Path
from db import EVIDENCE, ROOT, TABLES, connect, query, save_json, scalar, utc_now

PAGE = 16384
FIL_PAGE_TYPE, PAGE_LEVEL, INDEX_PAGE = 24, 64, 17855

def root_level(ibd, page_no):
    with open(ibd, 'rb') as f:
        f.seek(page_no * PAGE)
        page = f.read(PAGE)
    if int.from_bytes(page[FIL_PAGE_TYPE:FIL_PAGE_TYPE + 2], 'big') != INDEX_PAGE:
        raise AssertionError(f'page {page_no} of {ibd} is not an index page')
    return int.from_bytes(page[PAGE_LEVEL:PAGE_LEVEL + 2], 'big')

def run():
    target = EVIDENCE / 'index_stats' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    target.mkdir(parents=True)
    out = []
    with connect() as conn:
        db = scalar(conn, 'SELECT DATABASE()')
        datadir = Path(scalar(conn, 'SELECT @@datadir'))
        query(conn, 'ANALYZE TABLE ' + ', '.join(TABLES))
        stats = {}
        for r in query(conn, """SELECT table_name, index_name, stat_name, stat_value FROM mysql.innodb_index_stats
                                WHERE database_name = %s AND stat_name IN ('size', 'n_leaf_pages')""", (db,)):
            stats.setdefault((r['table_name'].lower(), r['index_name']), {})[r['stat_name']] = int(r['stat_value'])
        for table in TABLES:
            rows = scalar(conn, f'SELECT COUNT(*) FROM {table}')
            meta = query(conn, """SELECT i.NAME AS index_name, i.PAGE_NO AS page_no, d.PATH AS path
                                  FROM information_schema.INNODB_INDEXES i
                                  JOIN information_schema.INNODB_TABLES t ON t.TABLE_ID = i.TABLE_ID
                                  JOIN information_schema.INNODB_DATAFILES d ON d.SPACE = i.SPACE
                                  WHERE t.NAME = %s""", (f'{db}/{table}',))
            query(conn, f'FLUSH TABLES {table} FOR EXPORT')
            try:
                for m in meta:
                    path = Path(m['path']);  path = path if path.is_absolute() else datadir / path
                    level = root_level(path, int(m['page_no']))
                    s = stats[(table.lower(), m['index_name'])]
                    out.append({'table': table, 'index': m['index_name'], 'rows': rows, 'root_page': int(m['page_no']),
                                'height': level + 1, 'leaf_pages': s['n_leaf_pages'], 'total_pages': s['size'],
                                'non_leaf_pages': s['size'] - s['n_leaf_pages'],
                                'entries_per_leaf': round(rows / s['n_leaf_pages'], 1),
                                'avg_fanout': round(s['n_leaf_pages'] ** (1 / level), 1) if level else None,
                                'mib': round(s['size'] * PAGE / 2**20, 2)})
            finally:
                query(conn, 'UNLOCK TABLES')
        save_json(target / 'index_stats.json', {'recorded_at_utc': utc_now(), 'version': scalar(conn, 'SELECT VERSION()'),
                                                'page_bytes': PAGE, 'indexes': out})
    (EVIDENCE / 'latest_index_stats.txt').write_text(str(target.relative_to(ROOT)) + '\n')
    for r in out: print(r)

if __name__ == '__main__': run()
