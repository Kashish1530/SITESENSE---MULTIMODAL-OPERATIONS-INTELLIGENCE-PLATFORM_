
import json
import re
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
_BACKEND_DIR = str(PROJECT_ROOT / "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.config.settings import get_settings as _get_settings

INPUT_FILE = PROJECT_ROOT / "data" / "extracted" / "documents.json"

OUTPUT_DIR = PROJECT_ROOT / "data" / "extracted"

OUTPUT_FILE = OUTPUT_DIR / "chunks.json"


def _resolve_chunk_params(
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
) -> tuple[int, int]:
    """Read active chunk size & overlap from centralized Settings unless explicitly overridden."""
    s = _get_settings()
    size = s.CHUNK_SIZE if chunk_size is None else chunk_size
    overlap = s.CHUNK_OVERLAP if chunk_overlap is None else chunk_overlap
    return size, overlap


# Chunking configuration defaults from unified config (mutable via env without code edits)
CHUNK_SIZE, CHUNK_OVERLAP = _resolve_chunk_params()

_BANNER_PREFIX_RE = re.compile(
    r"^(?:(?:SITESENSE|ABC\s+COMPANY\s+WAREHOUSE)\s*\|\s*[^|]*?(?:\|\s*[^|]*?)?)?"
    r"Page\s+\d+(?:\s+of\s+\d+)?\s+",
    re.IGNORECASE,
)
_NUMBERED_HEADING_FLAT_RE = re.compile(
    r"^(\d+(?:\.\d+)*\.?\s+[^\n.!?]{3,100}?)"
    r"(?=\s+(?:The|This|A|An|In|For|On|At|As|By|To|Senior|Work|Only|Each|All|Records|"
    r"Induction|Supervisors|Materials|Inspectors|Operators|Drivers|Employees|Workers|"
    r"Contractors|Management|Before|During|After|When|Where|While|If|Local|Important|"
    r"Version|Defines|Sets|Establish|Applies|Purpose|Scope|Minimum|Control)\b|[.!?\n]|$)"
)
_APPENDIX_FLAT_RE = re.compile(
    r"^((?:Appendix|Section|Clause|Chapter)\s+[A-Z0-9.\-]+(?:\s*[—:\-–]\s*[^\n.!?]{2,80}?)?)"
    r"(?=\s+(?:Version|The|This|All|Each|Only|A|An|Before|During|When|Where)\b|[.!?\n]|$)",
    re.IGNORECASE,
)


def _section_heading_from_line(line: str) -> str | None:
    """Return the section heading for a single raw line, or None.

    A line qualifies as a section heading when it is an explicit Markdown
    heading, a ``Section|Clause|Appendix|Chapter ...`` label, or a short
    numbered title (e.g. ``4. Head, eye and face protection``). Numbered
    clause sentences (long, sentence-like, ending in ``.``) are rejected so
    clause text is never mistaken for a heading.
    """
    cleaned = _BANNER_PREFIX_RE.sub("", line.strip()).strip()
    if not cleaned:
        return None
    if re.match(r"^(?:SITESENSE|ABC COMPANY)\b.*\|", cleaned, re.IGNORECASE):
        return None
    md_m = re.match(r"^#{1,4}\s+(.+)$", cleaned)
    if md_m:
        heading = md_m.group(1).strip()
        return heading[:200] if heading else None
    # NOTE: bare "Clause W6.1" label lines are clause identifiers inside a
    # section, not section headings, so "Clause" is deliberately excluded.
    if re.match(r"^(?:Section|Appendix|Chapter)\s+[A-Z0-9.\-]+", cleaned, re.IGNORECASE) and len(cleaned) <= 120 and not cleaned.endswith("."):
        return cleaned[:200]
    num_m = re.match(r"^\d+(?:\.\d+)*\.?\s+([A-Z].*)$", cleaned)
    if num_m:
        rest = num_m.group(1).strip()
        words = rest.split()
        if (
            1 <= len(words) <= 9
            and len(cleaned) <= 120
            and not cleaned.endswith(".")
            and not any(ch in rest for ch in ".;:")
        ):
            return cleaned[:200]
    return None


def _split_page_into_segments(
    text: str,
    initial_heading: str | None = None,
) -> list[tuple[str | None, str]]:
    """Split one extracted page into (heading, text) segments.

    Headings are detected on **every** line of the page (not just the first
    lines), so a section that starts mid-page is tracked correctly. Text
    before the first heading on the page keeps ``initial_heading`` (the last
    heading seen on a previous page, when supplied).
    """
    segments: list[tuple[str | None, str]] = []
    current_heading = initial_heading
    buf: list[str] = []
    for raw_line in (text or "").splitlines():
        heading = _section_heading_from_line(raw_line)
        if heading is not None:
            if any(ln.strip() for ln in buf):
                segments.append((current_heading, "\n".join(buf)))
            current_heading = heading
            buf = [raw_line]
        else:
            buf.append(raw_line)
    if any(ln.strip() for ln in buf) or not segments:
        segments.append((current_heading, "\n".join(buf)))
    return [(h, t) for h, t in segments if t.strip()]


def extract_section_heading(
    text: str,
    page_number: int | None = None,
    fallback: str | None = None,
) -> str:
    """Extract the most likely section heading from raw or whitespace-normalized page/chunk text."""
    if not text or not text.strip():
        return fallback or (f"Page {page_number}" if page_number else "General Section")

    # 1. Inspect raw lines first when newlines are preserved (Markdown, DOCX, digital PDF)
    lines = [ln.strip() for ln in re.split(r"[\r\n]+", text) if ln.strip()]
    for ln in lines:
        cleaned = _BANNER_PREFIX_RE.sub("", ln).strip()
        if not cleaned:
            continue
        if re.match(r"^(?:SITESENSE|ABC COMPANY)\b.*\|", cleaned, re.IGNORECASE):
            continue
        md_m = re.match(r"^#{1,4}\s+(.+)$", cleaned)
        if md_m:
            md_body = md_m.group(1).strip()
            if len(lines) > 1 and len(md_body) <= 120:
                return md_body[:200]
            cleaned = md_body
        if re.match(r"^(?:Section|Clause|Appendix|Chapter)\s+[A-Z0-9.\-]+", cleaned, re.IGNORECASE) and len(cleaned) <= 120 and not cleaned.endswith("."):
            return cleaned[:200]
        if re.match(r"^\d+(?:\.\d+)*\.?\s+[A-Z]", cleaned) and len(cleaned) <= 120 and not cleaned.endswith("."):
            return cleaned[:200]

    # 2. Fall back to whitespace-flattened matching (common in PyPDF/stored DB chunks)
    flat = _BANNER_PREFIX_RE.sub("", normalize_text(text)).lstrip("#").strip()
    if flat:
        num_m = _NUMBERED_HEADING_FLAT_RE.match(flat)
        if num_m:
            candidate = num_m.group(1).strip(" :-")
            if len(candidate) >= 5:
                return candidate[:200]

        app_m = _APPENDIX_FLAT_RE.match(flat)
        if app_m:
            candidate = app_m.group(1).strip(" :-")
            if len(candidate) >= 5:
                return candidate[:200]

        title_m = re.match(
            r"^([A-Z][A-Za-z0-9,/&\-\s]{4,110}?)\s+(?:COMPANY\s+POLICY|SAFETY\s+HANDBOOK|POLICY\s+DOCUMENT)\b",
            flat,
        )
        if title_m:
            return title_m.group(1).strip()[:200]

    if fallback:
        return fallback
    return f"Page {page_number}" if page_number else "General Section"


def normalize_text(text: str) -> str:
    """
    Normalize whitespace introduced during PDF extraction.

    Joins wrapped lines without removing meaningful punctuation
    or bullet markers.
    """

    if not text:
        return ""

    # Replace newlines, tabs and repeated whitespace with one space.
    text = re.sub(r"\s+", " ", text)

    return text.strip()


def split_into_sentences(text: str) -> list:
    """
    Split text at sentence-ending punctuation.

    Sentence boundaries are preferred over arbitrary character
    positions.

    Headings without punctuation remain attached to their
    following content.
    """

    if not text:
        return []

    # Split after ., ! or ? when followed by whitespace.
    sentences = re.split(
        r"(?<=[.!?])\s+",
        text
    )

    return [
        sentence.strip()
        for sentence in sentences
        if sentence.strip()
    ]


def split_long_sentence(sentence: str, chunk_size: int | None = None) -> list:
    """
    Handle an unusually long sentence that exceeds CHUNK_SIZE.

    Prefer word boundaries instead of cutting through words.
    """
    effective_chunk_size, _ = _resolve_chunk_params(chunk_size=chunk_size)

    if len(sentence) <= effective_chunk_size:
        return [sentence]

    words = sentence.split()

    fragments = []
    current_words = []

    for word in words:

        candidate = " ".join(current_words + [word])

        if len(candidate) <= effective_chunk_size:
            current_words.append(word)

        else:

            if current_words:
                fragments.append(" ".join(current_words))

            current_words = [word]

    if current_words:
        fragments.append(" ".join(current_words))

    return fragments


def prepare_units(text: str, chunk_size: int | None = None) -> list:
    """
    Convert page text into sentence-level units.

    Oversized sentences are split at word boundaries.
    """

    normalized_text = normalize_text(text)

    if not normalized_text:
        return []

    sentences = split_into_sentences(normalized_text)

    units = []

    for sentence in sentences:

        fragments = split_long_sentence(sentence, chunk_size=chunk_size)

        units.extend(fragments)

    return units


def build_chunks(
    units: list,
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
) -> list:
    """
    Build chunks using sentence-level overlap.

    Each chunk targets CHUNK_SIZE characters.

    Consecutive chunks share complete trailing sentence units
    up to approximately CHUNK_OVERLAP characters.
    """
    effective_chunk_size, effective_chunk_overlap = _resolve_chunk_params(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )

    if not units:
        return []

    chunks = []

    start = 0
    total_units = len(units)

    while start < total_units:

        current_units = []
        current_length = 0

        end = start

        # Add complete units while respecting the target size.
        while end < total_units:

            unit = units[end]

            separator_length = 1 if current_units else 0

            new_length = (
                current_length
                + separator_length
                + len(unit)
            )

            if new_length > effective_chunk_size and current_units:
                break

            current_units.append(unit)
            current_length = new_length

            end += 1

            # An individual oversized word is kept intact.
            # Normally, oversized sentences have already been split.
            if current_length >= effective_chunk_size:
                break

        chunk_text = " ".join(current_units).strip()

        if chunk_text:
            chunks.append(chunk_text)

        if end >= total_units:
            break

        # Calculate sentence-level overlap for the next chunk.
        overlap_length = 0
        next_start = end

        for index in range(end - 1, start - 1, -1):

            unit_length = len(units[index])

            separator_length = 1 if overlap_length > 0 else 0

            proposed_length = (
                overlap_length
                + separator_length
                + unit_length
            )

            if proposed_length > effective_chunk_overlap:
                # Keep at least the most recent complete unit
                # when it is larger than the overlap target.
                if overlap_length == 0:
                    next_start = index

                break

            overlap_length = proposed_length
            next_start = index

        # Guarantee forward progress.
        if next_start <= start:
            next_start = end

        start = next_start

    return chunks


def split_text(
    text: str,
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
) -> list:
    """
    Main chunking function.

    Pipeline:
    1. Normalize extracted text.
    2. Split into sentences.
    3. Handle oversized sentences.
    4. Build chunks with sentence-level overlap.
    """

    units = prepare_units(text, chunk_size=chunk_size)

    return build_chunks(
        units,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )


def create_document_chunks(
    document: dict,
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
) -> list:
    """
    Generate chunks for every page of a document.

    Preserves source file, page-level, and extracted section-heading traceability.
    """

    document_chunks = []

    document_id = document["document_id"]
    active_section: str | None = None

    for page in document["pages"]:

        page_text = page["text"]

        page_number = page["page_number"]

        # Segment the page by every section heading on it (tracking the last
        # seen heading across the whole page and across pages), then chunk
        # each segment so every chunk carries its correct section heading.
        page_chunks: list[dict] = []
        segments = _split_page_into_segments(
            page_text,
            initial_heading=page.get("section_heading") or active_section,
        )
        for seg_heading, seg_text in segments:
            if seg_heading:
                active_section = seg_heading
            chunk_heading = seg_heading or active_section or f"Page {page_number}"
            for seg_chunk_text in split_text(
                seg_text,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
            ):
                page_chunks.append(
                    {"text": seg_chunk_text, "section_heading": chunk_heading}
                )

        for chunk_index, page_chunk in enumerate(
            page_chunks,
            start=1
        ):
            chunk_text = page_chunk["text"]
            chunk_heading = page_chunk["section_heading"]

            chunk_id = (
                f"{document_id}-"
                f"P{page_number:02d}-"
                f"C{chunk_index:02d}"
            )
            active_section = chunk_heading

            document_chunks.append({

                "chunk_id": chunk_id,

                "document_id": document_id,

                "document_type": document["document_type"],

                "source_file": document["source_file"],

                "page_number": page_number,

                "section_heading": chunk_heading,

                "chunk_index": chunk_index,

                "text": chunk_text,

                "character_count": len(chunk_text),

            })

    return document_chunks


def validate_chunks(chunks: list) -> None:
    """
    Validate generated chunk records.
    """

    chunk_ids = [
        chunk["chunk_id"]
        for chunk in chunks
    ]

    if len(chunk_ids) != len(set(chunk_ids)):
        raise ValueError("Duplicate chunk IDs detected.")

    for chunk in chunks:

        if not chunk["text"].strip():
            raise ValueError(
                f"Empty chunk detected: {chunk['chunk_id']}"
            )

        if chunk["character_count"] != len(chunk["text"]):
            raise ValueError(
                f"Character count mismatch: {chunk['chunk_id']}"
            )

    print("Chunk validation passed.")


def run_chunking():

    if not INPUT_FILE.exists():
        raise FileNotFoundError(
            f"Extraction file not found: {INPUT_FILE}"
        )

    with INPUT_FILE.open("r", encoding="utf-8") as file:
        data = json.load(file)

    all_chunks = []

    for document in data["documents"]:

        document_chunks = create_document_chunks(document)

        all_chunks.extend(document_chunks)

        print(
            f"{document['document_id']}: "
            f"{len(document_chunks)} chunks"
        )

    validate_chunks(all_chunks)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    output_data = {

        "dataset": data["dataset"],

        "chunk_size": CHUNK_SIZE,

        "chunk_overlap": CHUNK_OVERLAP,

        "chunking_strategy": "sentence_aware",

        "total_documents": len(data["documents"]),

        "total_chunks": len(all_chunks),

        "chunks": all_chunks,

    }

    with OUTPUT_FILE.open("w", encoding="utf-8") as file:

        json.dump(
            output_data,
            file,
            indent=4,
            ensure_ascii=False
        )

    print("\n" + "=" * 50)

    print("CHUNKING SUMMARY")

    print("=" * 50)

    print(f"Documents processed : {len(data['documents'])}")

    print(f"Total chunks        : {len(all_chunks)}")

    print(f"Chunk size          : {CHUNK_SIZE}")

    print(f"Chunk overlap       : {CHUNK_OVERLAP}")

    print("Strategy            : Sentence-aware")

    print(f"Output file         : {OUTPUT_FILE}")


if __name__ == "__main__":
    run_chunking()
