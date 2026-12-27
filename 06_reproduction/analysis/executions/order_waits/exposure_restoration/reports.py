from convert import scratch
import duckdb
from pathlib import Path
import sys
db=duckdb.connect(config={'threads':4,'memory_limit':'5GB','temp_directory':str(scratch/'reports'),'preserve_insertion_order':False})
for item in sys.argv[1:]:
    sql=Path(item+'.sql').read_text(encoding='utf-8-sig').replace('@root',scratch.as_posix())
    print(item,db.execute(sql).fetchall(),flush=True)
