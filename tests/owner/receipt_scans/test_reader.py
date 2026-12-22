"""`app/shared/ai.py` without the network: image preparation, and how the
Claude reader handles what the SDK hands back."""

import io
from types import SimpleNamespace

import pytest
from PIL import Image
from pillow_heif import from_pillow

from app.shared.ai import (
    DOCUMENT_SYSTEM_PROMPT,
    MAX_IMAGE_EDGE,
    ClaudeDocumentReader,
    ClaudeReceiptReader,
    DocumentExtraction,
    ReceiptExtraction,
    build_source_block,
    prepare_image,
)
from app.shared.exceptions import AiException


def image_bytes(size: tuple[int, int], fmt: str) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", size, "white").save(output, format=fmt)

    return output.getvalue()


def test_small_jpeg_is_sent_unchanged():
    original = image_bytes((800, 600), "JPEG")

    content, media_type = prepare_image(original, "image/jpeg")

    assert content == original
    assert media_type == "image/jpeg"


def test_large_image_is_scaled_down():
    content, media_type = prepare_image(image_bytes((4000, 3000), "PNG"), "image/png")

    assert media_type == "image/jpeg"
    assert max(Image.open(io.BytesIO(content)).size) == MAX_IMAGE_EDGE


def test_heic_is_converted_to_jpeg():
    heic = io.BytesIO()
    from_pillow(Image.new("RGB", (640, 480), "white")).save(heic, format="HEIF")

    content, media_type = prepare_image(heic.getvalue(), "image/heic")

    assert media_type == "image/jpeg"
    assert Image.open(io.BytesIO(content)).format == "JPEG"


def test_garbage_image_raises_a_clean_error():
    with pytest.raises(AiException):
        prepare_image(b"not an image", "image/png")


def test_pdf_is_sent_as_a_document():
    block = build_source_block(b"%PDF-1.4", "application/pdf")

    assert block["type"] == "document"
    assert block["source"]["media_type"] == "application/pdf"


EXTRACTION = ReceiptExtraction(
    is_vehicle_receipt=True,
    service_date="2026-03-14",
    odometer_km=1,
    garage_name=None,
    service_type=None,
    summary=None,
    total=None,
    currency=None,
    line_items=[],
    warnings=[],
)


def reader_returning(parsed_output) -> tuple[ClaudeReceiptReader, dict]:
    """A real reader whose SDK call is replaced; returns the captured kwargs."""

    reader = ClaudeReceiptReader(api_key="test", model="claude-test")
    captured: dict = {}

    async def fake_parse(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(
            parsed_output=parsed_output,
            stop_reason="end_turn",
            usage=SimpleNamespace(input_tokens=1_234, output_tokens=56),
        )

    reader.client = SimpleNamespace(messages=SimpleNamespace(parse=fake_parse))

    return reader, captured


async def test_claude_reader_returns_the_parsed_output():
    reader, captured = reader_returning(EXTRACTION)

    result = await reader.read(image_bytes((100, 100), "JPEG"), "image/jpeg")

    assert result.output == EXTRACTION
    # Tokens come back too, for the AI usage ledger.
    assert (result.usage.model, result.usage.input_tokens, result.usage.output_tokens) == (
        "claude-test",
        1_234,
        56,
    )
    assert captured["model"] == "claude-test"
    assert captured["output_format"] is ReceiptExtraction
    assert captured["messages"][0]["content"][0]["type"] == "image"


async def test_claude_reader_without_output_raises():
    reader, _ = reader_returning(None)

    with pytest.raises(AiException):
        await reader.read(image_bytes((100, 100), "JPEG"), "image/jpeg")


async def test_document_reader_uses_its_own_prompt_and_schema():
    reader = ClaudeDocumentReader(api_key="test", model="claude-test")
    captured: dict = {}

    async def fake_parse(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(
            parsed_output="reading",
            stop_reason="end_turn",
            usage=SimpleNamespace(input_tokens=10, output_tokens=5),
        )

    reader.client = SimpleNamespace(messages=SimpleNamespace(parse=fake_parse))

    result = await reader.read(b"%PDF-1.4", "application/pdf")

    assert result.output == "reading"
    assert captured["output_format"] is DocumentExtraction
    assert captured["system"] == DOCUMENT_SYSTEM_PROMPT
    assert captured["messages"][0]["content"][0]["type"] == "document"
