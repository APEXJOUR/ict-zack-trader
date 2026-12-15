import sys
import io

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

with open('pdf_text_dump.txt', 'r', encoding='utf-8') as f:
    text = f.read()

print(text[4000:10000])
