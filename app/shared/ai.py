"""Reading receipts and vehicle documents with AI.

Same shape as `storage.py` and `email.py`: services depend on the
`ReceiptReader` ABC, `get_receipt_reader()` hands out the real one, and
tests swap in a fake — so the suite never calls (or pays for) the API.

The model fills in `ReceiptExtraction`, a deliberately plain schema
(strings, numbers, lists). Turning those into dates and money, and
judging whether they make sense, is the caller's job, not the model's.
"""

import asyncio
import base64
import io
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

import anthropic
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener
from pydantic import BaseModel, Field

from app.core.config import settings
from app.shared.exceptions import AiException, ServiceUnavailableException

logger = logging.getLogger(__name__)

register_heif_opener()  # lets Pillow open iPhone HEIC photos

# Claude reads JPEG/PNG/GIF/WebP and PDF. Anything else (HEIC) is converted
# to JPEG first. Larger images are scaled down: beyond ~1568px on the long
# edge the API would shrink them anyway, so sending more only adds latency.
VISION_IMAGE_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}
MAX_IMAGE_EDGE = 1568


@dataclass(frozen=True)
class AiCallUsage:
    """What one AI call used, for cost tracking. Tokens are what the API
    bills; turning them into money depends on the model's price."""

    model: str
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class AiResult[T]:
    output: T
    usage: AiCallUsage


class ReceiptLineItem(BaseModel):
    description: str
    amount: float | None = Field(description="Line total, without currency symbol")


class ReceiptExtraction(BaseModel):
    """What the model reads off a receipt. Every field is optional:
    a blurry photo should give a partial draft, not an error."""

    is_vehicle_receipt: bool = Field(
        description="False if this isn't a receipt/invoice for vehicle work or parts",
    )
    service_date: str | None = Field(description="Date of the work, YYYY-MM-DD")
    odometer_km: int | None = Field(
        description="Odometer reading on the receipt, converted to km if in miles",
    )
    garage_name: str | None = Field(description="Business name, as printed")
    service_type: str | None = Field(
        description='Short category, e.g. "Oil change", "Brakes", "Tyres", "MOT"',
    )
    summary: str | None = Field(
        description="One sentence describing the work done, in the receipt's language",
    )
    total: float | None = Field(description="Amount paid, including tax")
    currency: str | None = Field(description="ISO 4217 code, e.g. GBP, EUR, USD")
    line_items: list[ReceiptLineItem]
    warnings: list[str] = Field(
        description="Anything unclear or unreadable the owner should double-check",
    )


SYSTEM_PROMPT = """\
You read vehicle service receipts and invoices for a car-history app.
Extract only what is printed on the document; never guess. Leave a field
null when it isn't there or can't be read, and say why in `warnings`.
Odometer readings: report in km (convert miles x 1.609, rounded).
If the document is not a receipt or invoice for vehicle work or parts,
set is_vehicle_receipt to false and leave the other fields null."""


class ReceiptReader(ABC):

    # Recorded on each scan: drafts from different models aren't comparable.
    model_name: str

    @abstractmethod
    async def read(
        self,
        content: bytes,
        content_type: str,
    ) -> AiResult[ReceiptExtraction]:
        """Extract a receipt. Raises `AiException` if the model can't."""


class ClaudeFileReader:
    """One Claude call that reads a file (photo or PDF) into a schema.
    The receipt and document readers differ only in prompt and schema."""

    def __init__(self, api_key: str, model: str):
        self.model_name = model
        self.client = anthropic.AsyncAnthropic(
            api_key=api_key,
            timeout=60,
            max_retries=2,
        )

    async def _extract[T: BaseModel](
        self,
        content: bytes,
        content_type: str,
        *,
        system: str,
        instruction: str,
        schema: type[T],
        what: str,
    ) -> AiResult[T]:
        """`what` names the file in errors: "receipt", "document"."""

        source_block = await asyncio.to_thread(
            build_source_block,
            content,
            content_type,
        )

        try:
            response = await self.client.messages.parse(
                model=self.model_name,
                max_tokens=2048,
                system=system,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            source_block,
                            {"type": "text", "text": instruction},
                        ],
                    }
                ],
                output_format=schema,
            )
        except anthropic.APIError as exc:
            logger.warning("Reading a %s failed: %s", what, exc)
            raise AiException(
                f"Couldn't read the {what} right now. Try again in a minute."
            ) from exc

        output = response.parsed_output

        if output is None:
            logger.warning(
                "Reading a %s gave no output (stop_reason=%s)",
                what,
                response.stop_reason,
            )
            raise AiException(f"Couldn't read this {what}. Try a clearer photo.")

        return AiResult(
            output=output,
            usage=AiCallUsage(
                model=self.model_name,
                input_tokens=response.usage.input_tokens,
                output_tokens=response.usage.output_tokens,
            ),
        )


class ClaudeReceiptReader(ClaudeFileReader, ReceiptReader):

    async def read(
        self,
        content: bytes,
        content_type: str,
    ) -> AiResult[ReceiptExtraction]:

        return await self._extract(
            content,
            content_type,
            system=SYSTEM_PROMPT,
            instruction="Extract this receipt.",
            schema=ReceiptExtraction,
            what="receipt",
        )


# ---- vehicle documents ---------------------------------------------------------

class DocumentExtraction(BaseModel):
    """What the model reads off a vehicle document. Optional throughout,
    like receipts: a partial reading beats an error."""

    is_vehicle_document: bool = Field(
        description="False if this isn't an insurance, registration, inspection "
        "or warranty document (or similar paper) for a vehicle",
    )
    kind: Literal["insurance", "registration", "inspection", "warranty", "other"] = Field(
        description="inspection = roadworthiness test (MOT, TÜV, ITV, contrôle technique…)",
    )
    title: str | None = Field(
        description='Short label, e.g. "Aviva car insurance", "MOT certificate"',
    )
    issued_on: str | None = Field(description="Start or issue date, YYYY-MM-DD")
    expires_on: str | None = Field(description="Expiry or end date, YYYY-MM-DD")
    registration_number: str | None = Field(
        description="The vehicle's number plate as printed, if shown",
    )
    warnings: list[str] = Field(
        description="Anything unclear or unreadable the owner should double-check",
    )


DOCUMENT_SYSTEM_PROMPT = """\
You read vehicle documents (insurance policies and certificates,
registration papers, roadworthiness test certificates, warranties) for a
car-history app. Extract only what is printed; never guess. Leave a field
null when it isn't there or can't be read, and say why in `warnings`.
Dates: read them in the document's own convention (day/month in most of the
world, month/day in the US) and give YYYY-MM-DD; if a date is ambiguous,
say so in `warnings`. Do not copy names, addresses or policy numbers into
`title`."""


class DocumentReader(ABC):

    model_name: str

    @abstractmethod
    async def read(
        self,
        content: bytes,
        content_type: str,
    ) -> AiResult[DocumentExtraction]:
        """Extract a vehicle document. Raises `AiException` if the model can't."""


class ClaudeDocumentReader(ClaudeFileReader, DocumentReader):

    async def read(
        self,
        content: bytes,
        content_type: str,
    ) -> AiResult[DocumentExtraction]:

        return await self._extract(
            content,
            content_type,
            system=DOCUMENT_SYSTEM_PROMPT,
            instruction="Extract this vehicle document.",
            schema=DocumentExtraction,
            what="document",
        )


def build_source_block(content: bytes, content_type: str) -> dict:
    """The message block for one file: PDFs as documents, images as
    (converted, scaled-down) images. CPU-bound — run it in a thread."""

    if content_type == "application/pdf":
        return {
            "type": "document",
            "source": {
                "type": "base64",
                "media_type": "application/pdf",
                "data": base64.b64encode(content).decode(),
            },
        }

    image_bytes, media_type = prepare_image(content, content_type)

    return {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": media_type,
            "data": base64.b64encode(image_bytes).decode(),
        },
    }


def prepare_image(content: bytes, content_type: str) -> tuple[bytes, str]:
    """Convert to a type Claude reads and cap the size. Returns the bytes
    unchanged when they're already fine."""

    try:
        image = Image.open(io.BytesIO(content))
        image.load()
    except Exception as exc:
        raise AiException("This file couldn't be opened as an image") from exc

    too_big = max(image.size) > MAX_IMAGE_EDGE

    if content_type in VISION_IMAGE_TYPES and not too_big:
        return content, content_type

    # Phone photos are often stored sideways with an EXIF "rotate me" flag.
    image = ImageOps.exif_transpose(image)
    image.thumbnail((MAX_IMAGE_EDGE, MAX_IMAGE_EDGE))

    output = io.BytesIO()
    image.convert("RGB").save(output, format="JPEG", quality=85)

    return output.getvalue(), "image/jpeg"


@lru_cache
def _build_reader(api_key: str, model: str) -> ReceiptReader:
    return ClaudeReceiptReader(api_key=api_key, model=model)


@lru_cache
def _build_document_reader(api_key: str, model: str) -> DocumentReader:
    return ClaudeDocumentReader(api_key=api_key, model=model)


def _ensure_key(feature: str) -> None:
    if not settings.anthropic_api_key:
        raise ServiceUnavailableException(
            f"{feature} isn't set up on this server (no ANTHROPIC_API_KEY)"
        )


def get_receipt_reader() -> ReceiptReader:
    """FastAPI dependency. One client per process."""

    _ensure_key("Receipt scanning")

    return _build_reader(settings.anthropic_api_key, settings.ai_model)


def get_document_reader() -> DocumentReader:
    """FastAPI dependency. One client per process."""

    _ensure_key("Document scanning")

    return _build_document_reader(settings.anthropic_api_key, settings.ai_model)
