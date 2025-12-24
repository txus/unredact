from pathlib import Path
import fitz
import os
import xray
from tqdm import tqdm


# Color constants (RGB 0-1 range)
YELLOW_HIGHLIGHT = (1, 1, 0)  # Bright yellow
WHITE_TEXT = (1, 1, 1)  # White
DEFAULT_FONT = "helv"  # Helvetica, always available in PDFs


def generate_output_filename(input_path: str) -> str:
    """Generate output filename by adding .unredacted before .pdf extension.

    Args:
        input_path: Path to input PDF file

    Returns:
        Path with .unredacted suffix added
    """
    path = Path(input_path)

    # If already has .unredacted, return as-is
    if ".unredacted" in path.stem:
        return str(path)

    # Insert .unredacted before extension
    new_name = f"{path.stem}.unredacted{path.suffix}"
    return str(path.parent / new_name)


def calculate_auto_font_size(bbox: tuple[float, float, float, float], text: str) -> float:
    """Calculate font size to fit text in bounding box.

    Args:
        bbox: Bounding box as (x0, y0, x1, y1)
        text: Text to fit in the box

    Returns:
        Font size in points
    """
    x0, y0, x1, y1 = bbox
    box_width = x1 - x0
    box_height = y1 - y0

    if len(text) == 0:
        return 10.0  # Default size for empty text

    # Use height as primary constraint (text should fill the box vertically)
    # Font size is roughly equal to the height for single-line text
    height_based_size = box_height * 0.85

    # Check if text would fit width-wise at this size
    # Average character width is ~0.5-0.6 * font_size for most fonts
    estimated_text_width = len(text) * height_based_size * 0.55

    if estimated_text_width > box_width:
        # Text too wide, scale down to fit width
        width_based_size = box_width / (len(text) * 0.55)
        size = min(width_based_size, height_based_size)
    else:
        size = height_based_size

    # Clamp between 6 and 24 points
    return max(6.0, min(24.0, size))


def extract_font_info_nearby(page: fitz.Page, bbox: tuple[float, float, float, float]) -> tuple[str, float] | None:
    """Extract font name and size from text NEAR the bounding box.

    Since the bbox is a black redaction box, we look at nearby text on the same
    line (horizontally adjacent) to get the original font style.

    Args:
        page: PyMuPDF page object
        bbox: Bounding box as (x0, y0, x1, y1)

    Returns:
        Tuple of (font_name, font_size) or None if extraction fails
    """
    try:
        x0, y0, x1, y1 = bbox
        box_height = y1 - y0

        # Expand the search area horizontally to find nearby text on the same line
        # Look 200 points left and right, keeping the same vertical position
        expanded_rect = fitz.Rect(
            max(0, x0 - 200),  # Look left
            y0 - 2,  # Slight vertical tolerance
            min(page.rect.width, x1 + 200),  # Look right
            y1 + 2
        )

        # Get text with detailed font information from the expanded area
        blocks = page.get_text("dict", clip=expanded_rect)

        # Collect all font info from nearby text
        fonts_found = []
        for block in blocks.get("blocks", []):
            if block.get("type") == 0:  # Text block
                for line in block.get("lines", []):
                    for span in line.get("spans", []):
                        font_name = span.get("font")
                        font_size = span.get("size")
                        span_bbox = span.get("bbox", (0, 0, 0, 0))

                        # Skip if this span is INSIDE the redaction box (it's just noise)
                        if (span_bbox[0] >= x0 - 5 and span_bbox[2] <= x1 + 5 and
                            span_bbox[1] >= y0 - 5 and span_bbox[3] <= y1 + 5):
                            continue

                        if font_name and font_size and font_size > 0:
                            fonts_found.append((font_name, float(font_size)))

        if fonts_found:
            # Return the most common font, or just the first one found
            return fonts_found[0]

        return None
    except Exception:
        return None


def estimate_text_width(text: str, font_size: float) -> float:
    """Estimate the width of text at a given font size.

    Args:
        text: The text to measure
        font_size: Font size in points

    Returns:
        Estimated width in points
    """
    # Average character width is roughly 0.5-0.6 * font_size for proportional fonts
    # Use 0.7 as a generous estimate to ensure full text fits including punctuation
    return len(text) * font_size * 0.7


def overlay_redaction(
    page: fitz.Page,
    bbox: tuple[float, float, float, float],
    text: str,
    last_font_info: tuple[str, float] | None = None
) -> tuple[bool, tuple[str, float] | None]:
    """Overlay white text on yellow highlight over a redaction area.

    Uses annotations to ensure the overlay appears ON TOP of black redaction boxes.

    Args:
        page: PyMuPDF page object to modify
        bbox: Bounding box as (x0, y0, x1, y1)
        text: Text to render
        last_font_info: Optional fallback font info from previous redaction

    Returns:
        Tuple of (success, font_info_used) where font_info_used can be passed
        to subsequent calls as last_font_info for rolling estimation
    """
    try:
        if not text:
            text = "[empty]"

        x0, y0, x1, y1 = bbox

        # Try to get font info from nearby text on the same line
        font_info = extract_font_info_nearby(page, bbox)

        if font_info:
            font_name, font_size = font_info
        elif last_font_info:
            # Use rolling font estimation from previous redaction
            font_name, font_size = last_font_info
        else:
            # Last resort: calculate based on bbox
            font_name = DEFAULT_FONT
            font_size = calculate_auto_font_size(bbox, text)

        # Track the font info we're using for rolling estimation
        used_font_info = (font_name, font_size)

        # Expand bbox horizontally if text doesn't fit at the detected font size
        # This ensures full text is visible for auditing
        box_width = x1 - x0
        estimated_width = estimate_text_width(text, font_size)

        if estimated_width > box_width:
            # Expand to the right, but don't exceed page width
            needed_expansion = estimated_width - box_width
            x1 = min(page.rect.width - 5, x1 + needed_expansion)

        rect = fitz.Rect(x0, y0, x1, y1)

        # Use a FreeText annotation - these render ON TOP of page content
        # including any existing redaction boxes
        # No fill (transparent) so white text appears on the black redaction
        # Yellow border to highlight that this is a revealed redaction
        annot = page.add_freetext_annot(
            rect,
            text,
            fontsize=font_size,
            fontname=font_name,
            text_color=WHITE_TEXT,
            fill_color=None,  # Transparent - shows white on black redaction
            border_color=YELLOW_HIGHLIGHT,
            align=fitz.TEXT_ALIGN_LEFT,
        )

        # Update the annotation to ensure it's rendered
        annot.update()

        return True, used_font_info
    except Exception as e:
        print(f"Warning: Failed to overlay redaction: {e}")
        return False, last_font_info  # Preserve last font info on failure


def unredact_pdf(filename: str, bad_redactions: dict) -> str:
    """Create unredacted version of PDF showing bad redactions.

    Args:
        filename: Path to input PDF file
        bad_redactions: Dict from xray.inspect() with format:
                       {page_num: [{'bbox': (x0,y0,x1,y1), 'text': 'exposed'}]}

    Returns:
        Path to output PDF file

    Raises:
        FileNotFoundError: If input file doesn't exist
        Exception: If PDF processing fails
    """
    # Validate input file exists
    if not os.path.exists(filename):
        raise FileNotFoundError(f"Input file not found: {filename}")

    # Open input PDF
    doc = fitz.open(filename)

    # Generate output filename
    output_path = generate_output_filename(filename)

    # Track statistics
    total_redactions = sum(len(redactions) for redactions in bad_redactions.values())
    pages_affected = len(bad_redactions)

    print(f"Processing {doc.page_count} pages...")

    # Rolling font estimation - remember last successful font detection
    # This helps when redactions cover entire lines with no nearby text
    last_font_info = None

    # Process each page
    for page_num in range(doc.page_count):
        page = doc[page_num]

        # Check if this page has bad redactions (xray uses 1-indexed page numbers)
        xray_page_num = page_num + 1
        if xray_page_num in bad_redactions:
            redactions = bad_redactions[xray_page_num]
            print(f"  Page {page_num + 1}: {len(redactions)} bad redaction(s)")

            # Overlay each bad redaction
            for redaction in redactions:
                bbox = redaction['bbox']
                text = redaction['text']
                _, last_font_info = overlay_redaction(page, bbox, text, last_font_info)

    # Save output PDF
    doc.save(output_path)
    doc.close()

    # Print summary
    if total_redactions > 0:
        print(f"\nFound {total_redactions} bad redaction(s) across {pages_affected} page(s)")
    else:
        print("\nNo bad redactions found - output is identical to input")

    print(f"Output saved to: {output_path}")

    return output_path


def unredact_pdf_to_folder(filename: str, bad_redactions: dict, output_folder: str) -> str | None:
    """Create unredacted version of PDF in specified output folder.

    Args:
        filename: Path to input PDF file
        bad_redactions: Dict from xray.inspect() with format:
                       {page_num: [{'bbox': (x0,y0,x1,y1), 'text': 'exposed'}]}
        output_folder: Directory to save the output file

    Returns:
        Path to output PDF file, or None if no redactions found

    Raises:
        FileNotFoundError: If input file doesn't exist
        Exception: If PDF processing fails
    """
    # Check if there are any redactions
    total_redactions = sum(len(redactions) for redactions in bad_redactions.values())
    if total_redactions == 0:
        return None

    # Validate input file exists
    if not os.path.exists(filename):
        raise FileNotFoundError(f"Input file not found: {filename}")

    # Open input PDF
    doc = fitz.open(filename)

    # Generate output path in the output folder
    input_name = Path(filename).stem
    output_path = str(Path(output_folder) / f"{input_name}.unredacted.pdf")

    pages_affected = len(bad_redactions)

    # Rolling font estimation
    last_font_info = None

    # Process each page
    for page_num in range(doc.page_count):
        page = doc[page_num]

        # Check if this page has bad redactions (xray uses 1-indexed page numbers)
        xray_page_num = page_num + 1
        if xray_page_num in bad_redactions:
            redactions = bad_redactions[xray_page_num]

            # Overlay each bad redaction
            for redaction in redactions:
                bbox = redaction['bbox']
                text = redaction['text']
                _, last_font_info = overlay_redaction(page, bbox, text, last_font_info)

    # Save output PDF
    doc.save(output_path)
    doc.close()

    return output_path


def unredact_batch(input_folder: str, output_folder: str | None = None) -> dict:
    """Process all PDFs in a folder and output unredacted versions.

    Only outputs files that were successfully unredacted and had redactions.
    Files with no redactions or that fail processing are skipped.

    Args:
        input_folder: Path to folder containing PDF files
        output_folder: Path to output folder. Defaults to <input_folder>_unredacted

    Returns:
        Dict with processing statistics:
        {
            'processed': int,      # Total PDFs examined
            'unredacted': int,     # PDFs with redactions found and processed
            'no_redactions': int,  # PDFs with no redactions (skipped)
            'failed': int,         # PDFs that failed processing
            'output_folder': str,  # Path to output folder
            'files': list[str]     # List of output file paths
        }
    """
    input_path = Path(input_folder)

    if not input_path.is_dir():
        raise NotADirectoryError(f"Input path is not a directory: {input_folder}")

    # Default output folder
    if output_folder is None:
        output_folder = str(input_path.parent / f"{input_path.name}_unredacted")

    output_path = Path(output_folder)

    # Create output folder if it doesn't exist
    output_path.mkdir(parents=True, exist_ok=True)

    # Find all PDFs
    pdf_files = sorted(input_path.glob("*.pdf"))

    if not pdf_files:
        print(f"No PDF files found in {input_folder}")
        return {
            'processed': 0,
            'unredacted': 0,
            'no_redactions': 0,
            'failed': 0,
            'output_folder': str(output_folder),
            'files': []
        }

    print(f"Output folder: {output_folder}\n")

    stats = {
        'processed': 0,
        'unredacted': 0,
        'no_redactions': 0,
        'failed': 0,
        'total_redactions': 0,
        'output_folder': str(output_folder),
        'files': []
    }

    # Progress bar tracking documents and redactions
    pbar = tqdm(pdf_files, desc="Processing", unit="doc")

    for pdf_file in pbar:
        stats['processed'] += 1
        filename = str(pdf_file)

        try:
            # Detect bad redactions
            bad_redactions = xray.inspect(filename)

            # Process the PDF
            result = unredact_pdf_to_folder(filename, bad_redactions, output_folder)

            if result:
                total = sum(len(r) for r in bad_redactions.values())
                stats['unredacted'] += 1
                stats['total_redactions'] += total
                stats['files'].append(result)
            else:
                stats['no_redactions'] += 1

        except Exception:
            stats['failed'] += 1

        # Update progress bar with current stats
        pbar.set_postfix({
            'docs': stats['unredacted'],
            'redactions': stats['total_redactions'],
            'skipped': stats['no_redactions'],
            'failed': stats['failed']
        })

    pbar.close()

    # Print summary
    print(f"\n{'='*50}")
    print(f"Batch processing complete:")
    print(f"  Processed:        {stats['processed']}")
    print(f"  Unredacted:       {stats['unredacted']} docs")
    print(f"  Total redactions: {stats['total_redactions']}")
    print(f"  No redactions:    {stats['no_redactions']}")
    print(f"  Failed:           {stats['failed']}")
    print(f"  Output folder:    {stats['output_folder']}")

    return stats
