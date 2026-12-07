"""Đọc và cắt đoạn (chunking) tài liệu nội bộ kèm siêu dữ liệu phân quyền (RBAC)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from app.config import settings

# Ánh xạ thư mục phòng ban -> danh sách vai trò được phép đọc tài liệu (mặc định fail-closed)
DEFAULT_DEPARTMENT_ROLES: dict[str, list[str]] = {
    "public": ["employee", "hr", "it", "finance", "admin"],
    "hr": ["hr", "admin"],
    "it": ["it", "admin"],
    "finance": ["finance", "admin"],
    "management": ["admin"],
}

SUPPORTED_EXTENSIONS = {".md", ".txt", ".pdf", ".docx"}


@dataclass
class DocumentChunk:
    source: str
    title: str
    section: str
    department: str
    allowed_roles: list[str]
    chunk_index: int
    text: str


def _read_file_text(file_path: Path) -> str:
    ext = file_path.suffix.lower()
    if ext in {".md", ".txt"}:
        return file_path.read_text(encoding="utf-8")

    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(file_path))
        pages = [page.extract_text() or "" for page in reader.pages]
        return "\n\n".join(p.strip() for p in pages if p.strip())

    if ext == ".docx":
        import xml.etree.ElementTree as ET
        import zipfile

        w_ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        paragraphs: list[str] = []
        with zipfile.ZipFile(file_path, "r") as zf:
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        for p in root.iter(f"{w_ns}p"):
            texts = [t.text for t in p.iter(f"{w_ns}t") if t.text]
            line = "".join(texts).strip()
            if line:
                paragraphs.append(line)
        return "\n\n".join(paragraphs)

    raise ValueError(f"Định dạng chưa được hỗ trợ: {ext}")


def _extract_title(text: str, fallback: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip()
    return fallback


def _resolve_access_metadata(file_path: Path, docs_root: Path, text: str) -> tuple[str, str, list[str]]:
    rel = file_path.relative_to(docs_root)
    department = rel.parts[0].lower() if len(rel.parts) > 1 else "management"
    allowed_roles = list(DEFAULT_DEPARTMENT_ROLES.get(department, [department, "admin"]))
    title = _extract_title(text, fallback=file_path.stem.replace("_", " ").title())

    # Hỗ trợ tệp siêu dữ liệu tùy chọn <tên_file>.meta.json để ghi đè quyền truy cập
    meta_file = file_path.with_suffix(file_path.suffix + ".meta.json")
    if meta_file.exists():
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        if isinstance(meta.get("title"), str) and meta["title"].strip():
            title = meta["title"].strip()
        if isinstance(meta.get("department"), str) and meta["department"].strip():
            department = meta["department"].strip().lower()
        if isinstance(meta.get("allowed_roles"), list) and meta["allowed_roles"]:
            allowed_roles = sorted({str(r).strip().lower() for r in meta["allowed_roles"] if str(r).strip()})

    return title, department, allowed_roles


def _split_into_sections(text: str, default_section: str) -> list[tuple[str, str]]:
    """Tách văn bản theo tiêu đề Markdown (## / ###) để giữ ngữ cảnh mục khi trích dẫn."""
    lines = text.splitlines()
    sections: list[tuple[str, list[str]]] = []
    current_heading = default_section
    buffer: list[str] = []

    heading_pattern = re.compile(r"^#{1,3}\s+(.+)$")

    for line in lines:
        match = heading_pattern.match(line.strip())
        if match:
            if buffer:
                content = "\n".join(buffer).strip()
                if content:
                    sections.append((current_heading, [content]))
                buffer = []
            current_heading = match.group(1).strip()
        else:
            buffer.append(line)

    if buffer:
        content = "\n".join(buffer).strip()
        if content:
            sections.append((current_heading, [content]))

    if not sections and text.strip():
        return [(default_section, text.strip())]

    return [(heading, "\n".join(parts).strip()) for heading, parts in sections]


def _chunk_text(text: str, chunk_size: int, chunk_overlap: int) -> list[str]:
    """Cắt đoạn theo ranh giới đoạn văn/câu, giữ chồng lặp để tránh mất ngữ cảnh."""
    clean = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not clean:
        return []
    if len(clean) <= chunk_size:
        return [clean]

    paragraphs = [p.strip() for p in clean.split("\n\n") if p.strip()]
    chunks: list[str] = []
    current = ""

    for para in paragraphs:
        candidate = f"{current}\n\n{para}".strip() if current else para
        if len(candidate) <= chunk_size:
            current = candidate
            continue

        if current:
            chunks.append(current)
            tail = current[-chunk_overlap:].strip() if chunk_overlap > 0 else ""
            current = f"{tail}\n\n{para}".strip() if tail else para
        else:
            current = para

        # Trường hợp 1 đoạn văn dài hơn chunk_size -> cắt theo khoảng trắng
        while len(current) > chunk_size:
            cut = current.rfind(" ", 0, chunk_size)
            if cut <= chunk_size // 2:
                cut = chunk_size
            piece = current[:cut].strip()
            chunks.append(piece)
            overlap_start = max(0, cut - chunk_overlap)
            current = current[overlap_start:].strip()

    if current:
        chunks.append(current)

    return chunks


def load_and_chunk_documents(
    docs_dir: Path | None = None,
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
) -> list[DocumentChunk]:
    """Quét toàn bộ thư mục tài liệu nội bộ và trả về danh sách các chunk đã gắn nhãn quyền."""
    root = (docs_dir or settings.DOCS_DIR).resolve()
    size = chunk_size or settings.RAG_CHUNK_SIZE
    overlap = chunk_overlap if chunk_overlap is not None else settings.RAG_CHUNK_OVERLAP

    if not root.exists():
        return []

    all_chunks: list[DocumentChunk] = []

    for file_path in sorted(root.rglob("*")):
        if not file_path.is_file():
            continue
        if file_path.name.startswith(".") or file_path.name.endswith(".meta.json"):
            continue
        if file_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue

        raw_text = _read_file_text(file_path).strip()
        if not raw_text:
            continue

        source = file_path.relative_to(root).as_posix()
        title, department, allowed_roles = _resolve_access_metadata(file_path, root, raw_text)
        sections = _split_into_sections(raw_text, default_section=title)

        chunk_idx = 0
        for section_name, section_body in sections:
            for piece in _chunk_text(section_body, chunk_size=size, chunk_overlap=overlap):
                enriched_text = f"[{title} - {section_name}]\n{piece}"
                all_chunks.append(
                    DocumentChunk(
                        source=source,
                        title=title,
                        section=section_name,
                        department=department,
                        allowed_roles=allowed_roles,
                        chunk_index=chunk_idx,
                        text=enriched_text,
                    )
                )
                chunk_idx += 1

    return all_chunks
