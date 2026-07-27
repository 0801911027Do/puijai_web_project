import os
import re
import json
import time
import urllib.request
import urllib.parse
from pathlib import Path
from typing import List, Dict, Any, Optional

from gemini_service import client, generate_content_with_fallback

# In-Memory & Persistent Storage for NotebookLM Studio
NOTEBOOK_STORAGE = {
    "sources": {},
    "notes": {},
    "artifacts": {}
}

def parse_and_chunk_text(text: str, source_id: str, source_name: str, chunk_size: int = 600) -> List[Dict[str, Any]]:
    """Splits raw text into numbered chunks with metadata for citation grounding."""
    cleaned = re.sub(r'\r\n|\r', '\n', text)
    paragraphs = [p.strip() for p in cleaned.split('\n') if p.strip()]
    
    chunks = []
    current_chunk = ""
    chunk_index = 1
    
    for p in paragraphs:
        if len(current_chunk) + len(p) + 1 <= chunk_size:
            current_chunk += (" " if current_chunk else "") + p
        else:
            if current_chunk:
                chunks.append({
                    "id": f"{source_id}_chunk_{chunk_index}",
                    "source_id": source_id,
                    "source_name": source_name,
                    "chunk_index": chunk_index,
                    "text": current_chunk.strip()
                })
                chunk_index += 1
            current_chunk = p
            
    if current_chunk:
        chunks.append({
            "id": f"{source_id}_chunk_{chunk_index}",
            "source_id": source_id,
            "source_name": source_name,
            "chunk_index": chunk_index,
            "text": current_chunk.strip()
        })
        
    return chunks

def add_text_source(title: str, text: str, source_type: str = "text") -> Dict[str, Any]:
    """Adds a raw text / markdown source to Notebook storage."""
    source_id = f"src_{time.time_ns()}"
    chunks = parse_and_chunk_text(text, source_id, title)
    
    source_data = {
        "id": source_id,
        "title": title,
        "type": source_type,
        "text": text,
        "chunks": chunks,
        "word_count": len(text.split()),
        "chunk_count": len(chunks),
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S")
    }
    NOTEBOOK_STORAGE["sources"][source_id] = source_data
    return source_data

def add_url_source(url: str) -> Dict[str, Any]:
    """Fetches text content from a web URL and adds it as a source."""
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(req, timeout=10) as response:
        html = response.read().decode('utf-8', errors='ignore')
    
    # Strip HTML tags
    clean_text = re.sub(r'<script.*?>.*?</script>', '', html, flags=re.DOTALL)
    clean_text = re.sub(r'<style.*?>.*?</style>', '', clean_text, flags=re.DOTALL)
    clean_text = re.sub(r'<[^>]+>', ' ', clean_text)
    clean_text = re.sub(r'\s+', ' ', clean_text).strip()
    
    parsed_url = urllib.parse.urlparse(url)
    domain_title = f"Web Source ({parsed_url.netloc})"
    return add_text_source(domain_title, clean_text, source_type="url")

def get_active_context(active_source_ids: Optional[List[str]] = None) -> str:
    """Combines active sources into formatted context with chunk numbers for citation."""
    sources = NOTEBOOK_STORAGE["sources"]
    target_ids = active_source_ids if active_source_ids else list(sources.keys())
    
    context_blocks = []
    citation_counter = 1
    
    for sid in target_ids:
        if sid in sources:
            src = sources[sid]
            context_blocks.append(f"=== Document Source: {src['title']} ===")
            for chunk in src["chunks"]:
                context_blocks.append(f"[{citation_counter}] {chunk['text']}")
                citation_counter += 1
                
    return "\n\n".join(context_blocks)

def answer_grounded_question(question: str, active_source_ids: Optional[List[str]] = None) -> Dict[str, Any]:
    """Answers user queries grounded in active Notebook sources if available, or using general AI knowledge."""
    context = get_active_context(active_source_ids)
    
    if context:
        prompt = f"""คุณคือ NotebookLM Grounded AI Assistant
หน้าที่ของคุณคือตอบคำถามของผู้ใช้อิงจาก "เอกสารแหล่งข้อมูล" ด้านล่างนี้เป็นหลัก

[เอกสารแหล่งข้อมูล]:
{context}

[คำถาม]:
{question}

[คำแนะนำ]:
1. ตอบคำถามอย่างชัดเจน กระชับ และตรงประเด็น
2. เมื่อระบุข้อเท็จจริงที่มาจากเอกสาร ให้ใช้อ้างอิงแบบตัวเลข [1], [2] ตามเลขประจำ chunk ในเอกสารเสมอ
3. หากในเอกสารมีข้อมูลไม่ครบถ้วน สามารถใช้ความรู้ทั่วไปช่วยเสริมคำตอบได้อย่างถูกต้องและเป็นมิตร
"""
    else:
        prompt = f"""คุณคือ AI ผู้ช่วยอัจฉริยะ ตอบคำถามของผู้ใช้ต่อไปนี้อย่างชัดเจน สุภาพ สรุปเนื้อหาเข้าใจง่าย และเป็นประโยชน์:

[คำถาม]:
{question}
"""

    history = [{"role": "user", "parts": [{"text": prompt}]}]
    try:
        # pyrefly: ignore [missing-argument]
        response = generate_content_with_fallback(client=client, contents=history, temperature=0.5)
        answer_text = response.text if (response and hasattr(response, 'text') and response.text) else "ขออภัยด้วยนะคะ ไม่สามารถประมวลผลคำตอบได้ในขณะนี้"
    except Exception as e:
        print(f"⚠️ Failed to generate answer: {e}")
        answer_text = f"ขออภัยด้วยนะคะ เกิดข้อผิดพลาดในการประมวลผลคำตอบ ({e})"
        
    used_citations = re.findall(r'\[(\d+)\]', answer_text)
    
    return {
        "answer": answer_text,
        "citations": list(set(used_citations))
    }

def generate_studio_artifact(artifact_type: str, active_source_ids: Optional[List[str]] = None) -> str:
    """Generates structured NotebookLM Studio artifacts (Study Guide, FAQ, Briefing Doc, Timeline, Mind Map)."""
    context = get_active_context(active_source_ids)
    context_text = context if context else "เอกสารทั่วไปและข้อมูลคำถามความรู้รอบตัว"
        
    prompts = {
        "study_guide": f"จงสร้าง Study Guide สรุปเนื้อหาสำคัญ สำหรับทบทวนการเรียน/การสอบ แบ่งเป็นหัวข้อหลัก คำอธิบาย และ Key Takeaways:\n\n{context_text}",
        "faq": f"จงสกัดคำถามที่พบบ่อย (FAQ) พร้อมคำตอบอย่างละเอียด 5-7 ข้อ:\n\n{context_text}",
        "briefing_doc": f"จงเขียน Briefing Doc (เอกสารสรุปผู้บริหาร) ประกอบด้วย Executive Summary, Key Highlights, Risks/Challenges, และ Action Items:\n\n{context_text}",
        "timeline": f"จงสกัด Timeline ลำดับเหตุการณ์หรือขั้นตอนสำคัญทั้งหมดเรียงตามลำดับเวลา:\n\n{context_text}",
        "mind_map": f"จงสร้าง Mind Map สรุปความเชื่อมโยงในรูปแบบ Markdown List / Tree Structure ที่อ่านเข้าใจง่าย:\n\n{context_text}"
    }
    
    prompt = prompts.get(artifact_type, prompts["study_guide"])
    history = [{"role": "user", "parts": [{"text": prompt}]}]
    try:
        # pyrefly: ignore [missing-argument]
        response = generate_content_with_fallback(client=client, contents=history, temperature=0.3)
        return response.text if (response and hasattr(response, 'text') and response.text) else "ไม่สามารถสร้าง Artifact ได้"
    except Exception as e:
        return f"เกิดข้อผิดพลาดในการสร้าง Artifact: {e}"


def generate_podcast_overview(active_source_ids: Optional[List[str]] = None) -> Dict[str, Any]:
    """Generates a NotebookLM Dual-Host Podcast Audio Script (Alex & Maya)."""
    context = get_active_context(active_source_ids)
    if not context:
        return {
            "title": "Audio Overview Unavailable",
            "script": [{"speaker": "Host", "text": "กรุณาอัปโหลดเอกสารก่อนสร้าง Audio Overview ครับ"}]
        }
        
    prompt = f"""จงแปลงเนื้อหาจากเอกสารต่อไปนี้ให้เป็น Podcast Script สนทนาอย่างออกรสออกชาติระหว่างโฮสต์ 2 คน:
- Alex (ชาย): สไตล์กระตือรือร้น ชอบถาม เจาะประเด็นตื่นเต้น
- Maya (หญิง): สไตล์ตกผลึก อธิบายลึกซึ้ง ให้ความหมายและข้อมูลเชิงลึก

โครงสร้างคำตอบให้ส่งเป็น JSON format ดังนี้เท่านั้น:
{{
  "title": "ชื่อตอน Podcast สรุปเนื้อหา",
  "script": [
    {{"speaker": "Alex", "text": "..."}},
    {{"speaker": "Maya", "text": "..."}}
  ]
}}

[เอกสาร]:
{context}
"""
    history = [{"role": "user", "parts": [{"text": prompt}]}]
    # pyrefly: ignore [missing-argument]
    response = generate_content_with_fallback(client=client, contents=history, temperature=0.7)
    
    try:
        clean_json = re.sub(r'```json\n|\n```|```', '', response.text).strip()
        data = json.loads(clean_json)
        return data
    except Exception:
        return {
            "title": "Audio Overview สรุปเนื้อหาเอกสาร",
            "script": [
                {"speaker": "Alex", "text": "สวัสดีครับทุกคน วันนี้เราจะมาเจาะลึกเนื้อหาเอกสารสุดน่าสนใจชุดนี้กันครับ!"},
                {"speaker": "Maya", "text": "ใช่แล้วค่ะ Alex จากเนื้อหาที่อัปโหลด มีประเด็นสำคัญหลายเรื่องที่เราไม่ควรมองข้ามเลยค่ะ"}
            ]
        }
