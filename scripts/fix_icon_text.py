import sys
sys.path.insert(0, r"C:\Users\alisa\OneDrive\Документы\MultiTool\HomeChats\Chat-8")
import common.sheets as s

STUB_ID = "afad346cdd3988a6"   # Экспозиция музея сибирской народной иконы
DONOR_ID = "cf1036aa62567437"  # убранная экскурсия по ней с Культуры.РФ

store = s.SheetStore(use_google=True)
ws = store._archive_worksheet()
values = ws.get_all_values()
header = [h.strip() for h in values[0]]
rows = [dict(zip(header, r)) for r in values[1:]]
donor = next((r for r in rows if r.get("id") == DONOR_ID), None)
if not donor:
    raise SystemExit("[-] донор в архиве не найден")

text_raw = (donor.get("text_raw") or "").strip()
text_short = (donor.get("text_short") or "").strip()
print("донор:", donor.get("title"))
print("text_raw:", len(text_raw), "| text_short:", text_short[:220])

live = store.rows
idx = {c: i for i, c in enumerate(live[0])}
target = next((n for n, r in enumerate(live[1:], start=2) if r and r[0].strip() == STUB_ID), None)
if target is None:
    raise SystemExit("[-] строка-получатель не найдена")

body = []
for name, value in (("text_raw", text_raw), ("text_short", text_short)):
    if value:
        body.append({
            "range": f"{s._col_letter(idx[name] + 1)}{target}",
            "values": [[value]],
        })
store.sheet.batch_update(body, value_input_option="USER_ENTERED")
print(f"[+] обновлено ячеек: {len(body)} в строке {target}")
