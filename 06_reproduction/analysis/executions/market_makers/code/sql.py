"""Run one SQL file with the approved limits. Usage: sql.py FILE"""
import sys

import classify

classify.connect("sql").execute(open(sys.argv[1]).read())
