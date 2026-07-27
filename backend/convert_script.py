import os
import re

file_path = r"c:\Users\USER\Downloads\puijai_web_project (4)\puijai_web_project\backend\chat_handler.py"
output_test = r"c:\Users\USER\Downloads\puijai_web_project (4)\puijai_web_project\backend\test_decoded_output.txt"

with open(file_path, "r", encoding="utf-8") as f:
    content = f.read()

def try_fix_line(line):
    if '犧' in line or '猶' in line:
        try:
            # Re-encode as gbk and decode as utf-8
            fixed = line.encode('gbk').decode('utf-8')
            return fixed
        except Exception as e:
            # If full line fails (due to some characters not in gbk), try regex replace of garbled chunks
            def fix_match(m):
                chunk = m.group(0)
                try:
                    return chunk.encode('gbk').decode('utf-8')
                except:
                    return chunk
            return re.sub(r'[\u4e00-\u9fa5\uff65-\uff9f]+', fix_match, line)
    return line

lines = content.splitlines()
fixed_lines = [try_fix_line(l) for l in lines]

fixed_content = "\n".join(fixed_lines)

with open(output_test, "w", encoding="utf-8") as f:
    f.write(fixed_content)

print("Conversion finished. Checking lines 228-260 of converted file:")
for i in range(228, min(260, len(fixed_lines))):
    print(f"L{i+1}: {fixed_lines[i]}")
