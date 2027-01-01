#!/bin/sh
# run.sh [count] [first seed] [differences to show]
cd "$(dirname "$0")"; T=$(mktemp -d); PY=../../../.venv/bin/python
$PY -c "import json,gen,sys; json.dump([gen.doc(s) for s in range($((${2:-0})),$((${2:-0}+${1:-200})))],open('$T/d.json','w'))"
node reference.mjs $T/d.json $T/r.json && $PY diff.py $T/d.json $T/r.json ${3:-6}; rm -r "$T"
