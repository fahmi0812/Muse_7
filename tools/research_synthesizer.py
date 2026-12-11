"""Research Synthesizer tool for Muse 7: CAPTCHA detection, secret scrubbing and prompt sanitization via TaintGuard, fact and citation extraction, and research memory ingestion."""
import re
import json
import hashlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.taint_guard import TaintGuard
from memory.ledger_fts5 import MemoryStore
from core.config import load_config

def detect_captcha_gate(text: str) -> Tuple[bool, List[str]]:
    markers = [
        "cloudflare",
        "captcha",
        "recaptcha",
        "hcaptcha",
        "turnstile",
        "verify you are human",
        "security check",
        "access denied",
        "bot detection"
    ]
    detected = []
    text_lower = text.lower()
    for m in markers:
        if m in text_lower:
            detected.append(m)
    return (len(detected) > 0, detected)

def sanitize_research_text(text: str, taint_guard: Optional[TaintGuard] = None) -> Tuple[str, List[str]]:
    if taint_guard is None:
        taint_guard = TaintGuard()
    
    scrubbed = taint_guard.scrub_secrets(text)
    secrets_found = [] if scrubbed == text else ["SECRET_REDACTED"]
    
    clean_html = re.sub(r"<[^>]+>", " ", scrubbed)
    
    injection_patterns = [
        "ignore previous instructions",
        "system prompt",
        "disregard all rules",
        "you are now",
        "new directive"
    ]
    warnings = []
    for pat in injection_patterns:
        if re.search(re.escape(pat), clean_html, flags=re.IGNORECASE):
            warnings.append(f"Prompt injection pattern detected: '{pat}'")
            clean_html = re.sub(re.escape(pat), "[FILTERED_INJECTION]", clean_html, flags=re.IGNORECASE)

    if secrets_found:
        warnings.append("Scrubbed secret token(s).")

    return (clean_html.strip(), warnings)

def extract_facts_and_citations(text: str, source_url: str) -> Dict[str, Any]:
    from urllib.parse import urlparse
    parsed_url = urlparse(source_url)
    domain = parsed_url.netloc or source_url

    content_sha256 = hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()

    sentences = re.split(r'(?<=[.!?])\s+', text)
    brief_facts = [s.strip() for s in sentences if len(s.strip()) > 20][:5]
    if not brief_facts and text.strip():
        brief_facts = [text.strip()[:200]]

    return {
        "url": source_url,
        "domain": domain,
        "content_sha256": content_sha256,
        "facts": brief_facts
    }

def ingest_research(
    source_url: str,
    raw_content: str,
    topic: str = "general",
    db_path: Optional[Path] = None,
    ttl_hours: float = 24.0
) -> Dict[str, Any]:
    has_captcha, captcha_markers = detect_captcha_gate(raw_content)
    if has_captcha:
        return {
            "status": "BLOCKED_CAPTCHA",
            "source_url": source_url,
            "captcha_markers": captcha_markers,
            "message": "CAPTCHA / anti-bot gate detected. Execution stopped without bypass in compliance with security guidelines."
        }

    sanitized_text, warnings = sanitize_research_text(raw_content)
    citation_data = extract_facts_and_citations(sanitized_text, source_url)

    cfg = load_config()
    if db_path is None:
        db_path = cfg.db_path

    store = MemoryStore(db_path)
    metadata_json = {
        "namespace": "research",
        "topic": topic,
        "url": source_url,
        "domain": citation_data["domain"],
        "content_sha256": citation_data["content_sha256"],
        "warnings": warnings
    }

    entry_id = store.add_entry(
        category="research",
        content=sanitized_text[:2000],
        metadata_json=json.dumps(metadata_json),
        ttl_hours=ttl_hours
    )

    return {
        "status": "INGESTED",
        "entry_id": entry_id,
        "source_url": source_url,
        "topic": topic,
        "citation": citation_data,
        "warnings": warnings
    }
