#!/bin/zsh -f
# Junta tudo na extensão que a app Claude instala: ponte-agente.mcpb
cd "${0:A:h}" || exit 1
/usr/bin/python3 -B - <<'FIM'
import json, re, sys
sys.path.insert(0, ".")
import ponte
m = json.load(open("manifest.json", encoding="utf-8"))
assert m["version"] == ponte.VERSAO, "versões diferentes no manifest.json e no ponte.py"
assert [t["name"] for t in m["tools"]] == list(ponte.FERRAMENTAS), "a lista de ferramentas do manifest.json está velha"
FIM
[[ $? == 0 ]] || exit 1
rm -f ponte-agente.mcpb
/usr/bin/zip -q -X ponte-agente.mcpb manifest.json ponte.py README.md && /usr/bin/unzip -l ponte-agente.mcpb
