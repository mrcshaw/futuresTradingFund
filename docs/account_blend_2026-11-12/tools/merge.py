import json, sys
seen, rows = set(), []
for p in sys.argv[2:]:
    try:
        data = json.load(open(p))
    except Exception as e:
        print("skip", p, str(e)[:60]); continue
    for r in data:
        if r["key"] in seen: continue
        seen.add(r["key"]); rows.append(r)
json.dump(rows, open(sys.argv[1], "w"))
print(len(rows), "strategies merged")
