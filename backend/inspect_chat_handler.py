import os
import re

file_path = r"c:\Users\USER\Downloads\puijai_web_project (4)\puijai_web_project\backend\chat_handler.py"

with open(file_path, "r", encoding="utf-8") as f:
    content = f.read()

lines = content.splitlines()

chinese_lines = []
garbled_lines = []

chinese_regex = re.compile(r'[\u4e00-\u9fa5]')

for idx, line in enumerate(lines, 1):
    if chinese_regex.search(line):
        chinese_lines.append((idx, line))
    if '犧' in line or '犹' in line:
        garbled_lines.append((idx, line))

print(f"Total lines: {len(lines)}")
print(f"Chinese lines count: {len(chinese_lines)}")
print(f"Garbled lines count: {len(garbled_lines)}")

print("\n--- Sample Chinese lines ---")
for idx, line in chinese_lines[:15]:
    print(f"L{idx}: {line}")

print("\n--- Sample Garbled lines ---")
for idx, line in garbled_lines[:10]:
    print(f"L{idx}: {line}")
