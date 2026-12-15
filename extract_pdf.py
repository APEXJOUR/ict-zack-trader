import pypdf
import sys
import io

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

reader = pypdf.PdfReader(r'C:\Users\Zack\Desktop\PIN\ICT MASTER CONCEPTS By Zakaria.pdf')
print(f"Total pages: {len(reader.pages)}")
full_text = []
for i, page in enumerate(reader.pages):
    full_text.append(f"=== PAGE {i+1} ===\n" + (page.extract_text() or ""))

out_path = "pdf_text_dump.txt"
with open(out_path, "w", encoding="utf-8") as f:
    f.write("\n".join(full_text))

print(f"Successfully extracted {len(reader.pages)} pages to {out_path}")
for i in range(min(5, len(reader.pages))):
    print(f"--- PAGE {i+1} ---")
    print((reader.pages[i].extract_text() or "")[:500])
