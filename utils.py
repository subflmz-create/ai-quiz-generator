"""Helper functions for the AI Quiz Generator."""

import pymupdf  # PyMuPDF (formerly imported as "fitz")


def extract_text_from_pdf(pdf_bytes: bytes):
    """Extract text from a PDF file's bytes.

    Returns a tuple: (text, page_count).
    The pages are joined together with a page marker so the AI can see
    where each page starts.
    """
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        pages = []
        for page_number, page in enumerate(doc, start=1):
            page_text = page.get_text("text").strip()
            pages.append(f"--- Page {page_number} ---\n{page_text}")
        text = "\n\n".join(pages)
        page_count = doc.page_count
    finally:
        doc.close()

    return text, page_count
