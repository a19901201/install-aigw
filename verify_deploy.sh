#!/usr/bin/env bash
# 部署後驗證：/v1/models 具名清單 + DB 白名單複查（不輸出任何金鑰欄位）
sleep 3
sudo -n bash -c 'curl -s -H "Authorization: Bearer $(cat /tmp/mk.txt)" http://127.0.0.1:4000/v1/models' > /tmp/models.json
python3 - <<'PY'
import json
d = json.load(open("/tmp/models.json"))
for m in sorted(x["id"] for x in d["data"]):
    print("MODEL:", m)
PY
DB=$(sudo -n docker ps --format '{{.Names}}' | grep -iE 'db|postgres' | head -1)
PGU=$(sudo -n docker exec "$DB" env | grep '^POSTGRES_USER=' | cut -d= -f2-)
[ -z "$PGU" ] && PGU=postgres
sudo -n docker exec "$DB" psql -U "$PGU" -d litellm -c 'select key_alias, models from "LiteLLM_VerificationToken" order by key_alias;'
rm -f /tmp/models.json