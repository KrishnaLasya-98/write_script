"""Selective visual inspection for PDF content extraction.

This module implements intelligent decision-making for when to use VLM
(Visual Language Models) to inspect PDF page images, balancing cost
against extraction quality.
"""

from pathlib import Path
from typing import Any
import json


class VisualInspectionDecision:
    """Determines when to use VLM for page content extraction."""
    
    @staticmethod
    def should_inspect_page(page_data: dict) -> tuple[bool, str]:
        """Decide if page needs VLM inspection.
        
        Args:
            page_data: Page metadata including text extraction confidence,
                      layout info, component type, etc.
        
        Returns:
            Tuple of (should_inspect: bool, reason: str)
        """
        reasons = []
        
        # Low text extraction confidence
        text_confidence = page_data.get("text_extraction_confidence", 1.0)
        if text_confidence < 0.7:
            reasons.append(f"low_text_confidence_{text_confidence:.2f}")
        
        # Detected as image-heavy layout
        if page_data.get("is_image_heavy"):
            reasons.append("image_heavy_layout")
        
        # Component type hints visual content
        component_type = page_data.get("component_type", "")
        visual_types = {"diagram", "table", "map", "timeline", "illustration", "chart", "graph"}
        if component_type.lower() in visual_types:
            reasons.append(f"visual_component_type:{component_type}")
        
        # Extremely low character count but page exists
        char_count = page_data.get("char_count", 0)
        if char_count < 50 and page_data.get("page_number"):
            reasons.append("suspected_visual_only_page")
        
        # High image count
        image_count = page_data.get("image_count", 0)
        if image_count > 2:
            reasons.append(f"high_image_count_{image_count}")
        
        # Table detected
        table_count = page_data.get("table_count", 0)
        if table_count > 0:
            reasons.append(f"table_detected_{table_count}")
        
        return (len(reasons) > 0, " | ".join(reasons))
    
    @staticmethod
    def prioritize_pages(
        pages: list[dict],
        budget_limit: int | None = None,
    ) -> list[tuple[dict, str]]:
        """Prioritize which pages to inspect within budget.
        
        Args:
            pages: List of page data dicts
            budget_limit: Max number of pages to inspect (None = no limit)
        
        Returns:
            List of (page_data, reason) tuples, sorted by priority
        """
        # Score and sort pages by inspection priority
        scored_pages = []
        for page in pages:
            should_inspect, reason = VisualInspectionDecision.should_inspect_page(page)
            if should_inspect:
                priority = VisualInspectionDecision._calculate_priority(page, reason)
                scored_pages.append((priority, page, reason))
        
        # Sort by priority (highest first)
        scored_pages.sort(reverse=True, key=lambda x: x[0])
        
        # Apply budget limit if specified
        if budget_limit is not None:
            scored_pages = scored_pages[:budget_limit]
        
        return [(page, reason) for _, page, reason in scored_pages]
    
    @staticmethod
    def _calculate_priority(page_data: dict, reason: str) -> float:
        """Calculate inspection priority score.
        
        Args:
            page_data: Page metadata
            reason: Inspection reason string
        
        Returns:
            Priority score (higher = more urgent)
        """
        priority = 0.0
        
        # Critical visual components (highest priority)
        if "diagram" in reason or "table" in reason:
            priority += 10.0
        
        # Very low text confidence
        text_conf = page_data.get("text_extraction_confidence", 1.0)
        if text_conf < 0.3:
            priority += 8.0
        elif text_conf < 0.5:
            priority += 5.0
        elif text_conf < 0.7:
            priority += 3.0
        
        # Image-heavy pages
        if "image_heavy" in reason:
            priority += 4.0
        
        # Multiple images
        image_count = page_data.get("image_count", 0)
        priority += min(image_count * 0.5, 3.0)
        
        # Suspected visual-only page
        if "visual_only" in reason:
            priority += 6.0
        
        return priority


def inspect_visual_pages(
    document: Any,  # PDF document object
    structure: dict,  # Document structure
    selected_lesson: dict,  # Selected lesson info
    vlm_backend: str = "gpt4o",
    budget_limit: int | None = None,
    cache_dir: Path | None = None,
) -> dict:
    """Perform selective VLM inspection of PDF pages.
    
    Args:
        document: PDF document object
        structure: Document structure with page metadata
        selected_lesson: Lesson selection info
        vlm_backend: VLM provider to use ("gpt4o", "gemini", "claude")
        budget_limit: Max pages to inspect (cost control)
        cache_dir: Directory for caching inspection results
    
    Returns:
        Dict with visual inspection results keyed by page number
    """
    # Extract page metadata for lesson
    lesson_pages = _get_lesson_pages(selected_lesson, structure)
    
    # Prioritize pages for inspection
    pages_to_inspect = VisualInspectionDecision.prioritize_pages(
        lesson_pages,
        budget_limit=budget_limit,
    )
    
    if not pages_to_inspect:
        return {}
    
    # Check cache for existing results
    inspection_results = {}
    pages_needing_inspection = []
    
    if cache_dir:
        for page_data, reason in pages_to_inspect:
            cached_result = _load_cached_inspection(
                cache_dir,
                document,
                page_data["page_number"],
            )
            if cached_result:
                inspection_results[page_data["page_number"]] = cached_result
            else:
                pages_needing_inspection.append((page_data, reason))
    else:
        pages_needing_inspection = pages_to_inspect
    
    # Perform VLM inspection on uncached pages
    for page_data, reason in pages_needing_inspection:
        page_num = page_data["page_number"]
        
        # Get page image
        page_image_path = _get_page_image(document, page_num)
        if not page_image_path or not page_image_path.exists():
            continue
        
        # Call VLM
        try:
            result = _inspect_page_with_vlm(
                page_image_path=page_image_path,
                page_data=page_data,
                reason=reason,
                vlm_backend=vlm_backend,
            )
            
            inspection_results[page_num] = result
            
            # Cache result
            if cache_dir:
                _cache_inspection_result(
                    cache_dir,
                    document,
                    page_num,
                    result,
                )
        
        except Exception as e:
            # Log error but continue with other pages
            inspection_results[page_num] = {
                "error": str(e),
                "success": False,
            }
    
    return inspection_results


def _get_lesson_pages(selected_lesson: dict, structure: dict) -> list[dict]:
    """Extract page metadata for selected lesson.
    
    Args:
        selected_lesson: Lesson selection info
        structure: Document structure
    
    Returns:
        List of page metadata dicts
    """
    start_page = selected_lesson.get("start_page", 1)
    end_page = selected_lesson.get("end_page", start_page)
    
    pages = []
    for page in structure.get("pages", []):
        page_num = page.get("page_number", 0)
        if start_page <= page_num <= end_page:
            pages.append(page)
    
    return pages


def _get_page_image(document: Any, page_num: int) -> Path | None:
    """Get rendered image of PDF page.
    
    Args:
        document: PDF document object
        page_num: Page number
    
    Returns:
        Path to page image if available
    """
    # This is a placeholder - actual implementation would depend on
    # how page images are generated in the PDF pipeline
    # Typically they'd be exported during analyze phase
    
    # Check common locations
    possible_paths = [
        Path(f"page_images/page_{page_num}.png"),
        Path(f"artifacts/pages/page_{page_num}.png"),
    ]
    
    for path in possible_paths:
        if path.exists():
            return path
    
    return None


def _inspect_page_with_vlm(
    page_image_path: Path,
    page_data: dict,
    reason: str,
    vlm_backend: str,
) -> dict:
    """Inspect page using VLM.
    
    Args:
        page_image_path: Path to page image
        page_data: Page metadata
        reason: Reason for inspection
        vlm_backend: VLM provider
    
    Returns:
        Inspection result dict
    """
    # Build prompt based on inspection reason
    prompt = _build_inspection_prompt(page_data, reason)
    
    # Call appropriate VLM backend
    if vlm_backend == "gpt4o":
        result = _call_gpt4o(page_image_path, prompt)
    elif vlm_backend == "gemini":
        result = _call_gemini(page_image_path, prompt)
    elif vlm_backend == "claude":
        result = _call_claude(page_image_path, prompt)
    else:
        raise ValueError(f"Unknown VLM backend: {vlm_backend}")
    
    return {
        "success": True,
        "content": result,
        "reason": reason,
        "backend": vlm_backend,
    }


def _build_inspection_prompt(page_data: dict, reason: str) -> str:
    """Build VLM prompt based on page and inspection reason.
    
    Args:
        page_data: Page metadata
        reason: Inspection reason
    
    Returns:
        Prompt string
    """
    component_type = page_data.get("component_type", "content")
    
    if "diagram" in reason:
        return (
            "This page contains a diagram or illustration. "
            "Please describe the diagram in detail, including all labels, "
            "arrows, and relationships shown. Extract any text visible in the diagram."
        )
    elif "table" in reason:
        return (
            "This page contains a table. "
            "Please extract the table structure and all cell contents, "
            "preserving row and column relationships. "
            "Format as markdown table if possible."
        )
    elif "low_text_confidence" in reason:
        return (
            "Text extraction from this page had low confidence. "
            "Please read and transcribe all visible text on the page, "
            "preserving structure (headings, paragraphs, lists, etc.)."
        )
    elif "visual_only" in reason:
        return (
            "This page appears to be primarily visual content. "
            "Please describe what is shown, including any text, "
            "images, diagrams, or other visual elements."
        )
    else:
        return (
            f"This page is part of a {component_type} section. "
            "Please extract and describe all content, "
            "including text, images, diagrams, and their relationships."
        )


def _call_gpt4o(image_path: Path, prompt: str) -> str:
    """Call GPT-4o vision API.
    
    This is a placeholder implementation.
    Actual implementation would use OpenAI SDK.
    """
    # Placeholder - actual implementation would call OpenAI API
    # import openai
    # response = openai.ChatCompletion.create(...)
    return f"[GPT-4o inspection result for {image_path}]"


def _call_gemini(image_path: Path, prompt: str) -> str:
    """Call Gemini vision API.
    
    This is a placeholder implementation.
    Actual implementation would use Google AI SDK.
    """
    # Placeholder - actual implementation would call Gemini API
    return f"[Gemini inspection result for {image_path}]"


def _call_claude(image_path: Path, prompt: str) -> str:
    """Call Claude vision API.
    
    This is a placeholder implementation.
    Actual implementation would use Anthropic SDK.
    """
    # Placeholder - actual implementation would call Claude API
    return f"[Claude inspection result for {image_path}]"


def _load_cached_inspection(
    cache_dir: Path,
    document: Any,
    page_num: int,
) -> dict | None:
    """Load cached inspection result.
    
    Args:
        cache_dir: Cache directory
        document: PDF document
        page_num: Page number
    
    Returns:
        Cached result if available
    """
    # Compute cache key from PDF hash and page number
    pdf_hash = _compute_pdf_hash(document)
    cache_file = cache_dir / "visual_inspections" / f"{pdf_hash}_page{page_num}.json"
    
    if cache_file.exists():
        try:
            return json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            pass
    
    return None


def _cache_inspection_result(
    cache_dir: Path,
    document: Any,
    page_num: int,
    result: dict,
) -> None:
    """Cache inspection result.
    
    Args:
        cache_dir: Cache directory
        document: PDF document
        page_num: Page number
        result: Inspection result to cache
    """
    pdf_hash = _compute_pdf_hash(document)
    cache_file = cache_dir / "visual_inspections" / f"{pdf_hash}_page{page_num}.json"
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    
    cache_file.write_text(
        json.dumps(result, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def _compute_pdf_hash(document: Any) -> str:
    """Compute hash of PDF for caching.
    
    Args:
        document: PDF document
    
    Returns:
        Hash string
    """
    # Placeholder - actual implementation would hash PDF content
    # For now, use document path if available
    if hasattr(document, "name"):
        import hashlib
        return hashlib.md5(str(document.name).encode()).hexdigest()[:16]
    return "unknown"
