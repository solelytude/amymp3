"""Persistent settings and output-to-source references."""
import json, sqlite3, os
from pathlib import Path
class Store:
    def __init__(self):
        p=Path(os.getenv("DATA_DIR","data")); p.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(p/"anymp3.sqlite3")
        self.db.execute("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
        self.db.commit()
    def get(self,k,default=None):
        row=self.db.execute("SELECT v FROM kv WHERE k=?",(json.dumps(k),)).fetchone()
        return json.loads(row[0]) if row else default
    def put(self,k,v):
        self.db.execute("INSERT OR REPLACE INTO kv VALUES (?,?)",(json.dumps(k),json.dumps(v)))
        self.db.commit()
    def delete(self,k):
        self.db.execute("DELETE FROM kv WHERE k=?",(json.dumps(k),)); self.db.commit()
