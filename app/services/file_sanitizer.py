"""Validacion y sanitizacion segura de imagenes antes de Storage y Gemini."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from io import BytesIO
import re
from uuid import UUID, uuid4
import warnings

from fastapi import status
from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.errors import AppError


MAX_IMAGE_BYTES = 8 * 1024 * 1024  # 8 MB
MAX_DIMENSION_PX = 4096
MAX_IMAGE_PIXELS = MAX_DIMENSION_PX * MAX_DIMENSION_PX

# Proteccion global contra decompression bombs en Pillow
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

_SUSPICIOUS_POLYGLOT_MARKERS = (
    b"<script",
    b"<?php",
    b"%PDF-",
    b"PK\x03\x04",
    b"#!/",
)


@dataclass(frozen=True, slots=True)
class SanitizedReceiptImage:
    """Imagen validada, re-codificada sin EXIF/GPS y lista para Storage/IA."""

    jpeg_bytes: bytes
    sha256_hex: str
    width: int
    height: int
    object_path: str


def _reject_image(code: str, message: str) -> AppError:
    return AppError(
        status_code=status.HTTP_400_BAD_REQUEST,
        code=code,
        message=message,
    )


def _detect_magic_format(raw: bytes) -> str:
    """Identifica formato real mediante magic bytes (ignora Content-Type y extension)."""
    if len(raw) < 12:
        raise _reject_image("invalid_image_format", "Archivo vacio o demasiado pequeno.")
    if raw.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "WEBP"
    raise _reject_image(
        "invalid_image_format",
        "Formato no soportado. Usa una imagen JPEG, PNG o WebP valida.",
    )


def _check_polyglot_structure(raw: bytes, fmt: str) -> None:
    """Detecta cargas polyglot o bytes anexados fuera de la estructura de la imagen."""
    if fmt == "JPEG":
        # Todo JPEG legitimo termina en marcador EOI FF D9 (tolerando relleno nulo minimo)
        if not raw.rstrip(b"\x00").endswith(b"\xff\xd9"):
            raise _reject_image(
                "polyglot_rejected",
                "La imagen JPEG contiene datos anexados no permitidos.",
            )
        # Inspeccionar cabecera/segmentos previos a Start Of Scan (FF DA) por payloads incrustados
        sos_index = raw.find(b"\xff\xda")
        header_slice = raw[:sos_index] if sos_index > 0 else raw[:65536]
        lowered = header_slice.lower()
        for marker in _SUSPICIOUS_POLYGLOT_MARKERS:
            if marker.lower() in lowered:
                raise _reject_image(
                    "polyglot_rejected",
                    "Se detecto contenido incrustado no permitido en la imagen.",
                )

    elif fmt == "PNG":
        # Recorrer chunks PNG hasta IEND y rechazar cualquier dato posterior
        pos = 8
        total_len = len(raw)
        found_iend = False
        while pos + 8 <= total_len:
            chunk_len = int.from_bytes(raw[pos : pos + 4], "big")
            chunk_type = raw[pos + 4 : pos + 8]
            next_pos = pos + 12 + chunk_len
            if next_pos > total_len:
                raise _reject_image("invalid_image_format", "Estructura PNG truncada o corrupta.")
            if chunk_type in {b"tEXt", b"zTXt", b"iTXt"}:
                chunk_data = raw[pos + 8 : pos + 8 + chunk_len].lower()
                for marker in _SUSPICIOUS_POLYGLOT_MARKERS:
                    if marker.lower() in chunk_data:
                        raise _reject_image(
                            "polyglot_rejected",
                            "Metadatos PNG contienen codigo no permitido.",
                        )
            pos = next_pos
            if chunk_type == b"IEND":
                found_iend = True
                break
        if not found_iend or pos != total_len:
            raise _reject_image(
                "polyglot_rejected",
                "La imagen PNG contiene datos anexados tras el cierre.",
            )

    elif fmt == "WEBP":
        riff_size = int.from_bytes(raw[4:8], "little") + 8
        if riff_size != len(raw):
            raise _reject_image(
                "polyglot_rejected",
                "La imagen WebP contiene datos anexados no permitidos.",
            )


def sanitize_receipt_image(raw_bytes: bytes, *, user_id: UUID) -> SanitizedReceiptImage:
    """Valida firma real, tamano, dimensiones, anti-polyglot, re-codifica sin EXIF y calcula SHA-256."""
    if not raw_bytes:
        raise _reject_image("empty_file", "El archivo enviado esta vacio.")
    if len(raw_bytes) > MAX_IMAGE_BYTES:
        raise AppError(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            code="file_too_large",
            message="La imagen supera el limite maximo de 8 MB.",
        )

    fmt = _detect_magic_format(raw_bytes)
    _check_polyglot_structure(raw_bytes, fmt)

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw_bytes)) as probe_img:
                if probe_img.format not in {"JPEG", "PNG", "WEBP"}:
                    raise _reject_image("invalid_image_format", "Formato de imagen no permitido.")
                probe_img.verify()

            with Image.open(BytesIO(raw_bytes)) as img:
                transposed = ImageOps.exif_transpose(img)
                width, height = transposed.size
                if width <= 0 or height <= 0:
                    raise _reject_image("invalid_image_format", "Dimensiones de imagen invalidas.")
                if width > MAX_DIMENSION_PX or height > MAX_DIMENSION_PX:
                    raise _reject_image(
                        "image_dimensions_exceeded",
                        f"La imagen supera el limite de {MAX_DIMENSION_PX}x{MAX_DIMENSION_PX} px.",
                    )
                if width * height > MAX_IMAGE_PIXELS:
                    raise _reject_image(
                        "image_pixels_exceeded",
                        "La imagen excede la densidad maxima permitida.",
                    )

                # Inspeccionar textos de info residual por patrones sospechosos
                for val in transposed.info.values():
                    if isinstance(val, (str, bytes)):
                        raw_val = val.encode("utf-8", "ignore") if isinstance(val, str) else val
                        if re.search(rb"<script|<\?php|%PDF-|PK\x03\x04", raw_val, flags=re.IGNORECASE):
                            raise _reject_image(
                                "polyglot_rejected",
                                "Metadatos de imagen rechazados por seguridad.",
                            )

                # Reconstruir lienzo RGB limpio (elimina EXIF, GPS, XMP y perfiles embebidos)
                if transposed.mode in {"RGBA", "LA"} or (
                    transposed.mode == "P" and "transparency" in transposed.info
                ):
                    rgba = transposed.convert("RGBA")
                    clean_img = Image.new("RGB", rgba.size, (255, 255, 255))
                    clean_img.paste(rgba, mask=rgba.split()[3])
                else:
                    clean_img = Image.new("RGB", transposed.size)
                    clean_img.paste(transposed.convert("RGB"))

                out_buffer = BytesIO()
                clean_img.save(out_buffer, format="JPEG", quality=88, optimize=True)
                jpeg_bytes = out_buffer.getvalue()
    except AppError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise _reject_image(
            "decompression_bomb_rejected",
            "Imagen rechazada por proteccion contra bombas de descompresion.",
        ) from exc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise _reject_image(
            "invalid_image_format",
            "No fue posible decodificar la imagen de forma segura.",
        ) from exc

    if len(jpeg_bytes) > MAX_IMAGE_BYTES:
        raise AppError(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            code="file_too_large",
            message="La imagen procesada supera el limite maximo de 8 MB.",
        )

    sha256_hex = hashlib.sha256(jpeg_bytes).hexdigest()
    object_path = f"{user_id}/{uuid4()}.jpg"

    return SanitizedReceiptImage(
        jpeg_bytes=jpeg_bytes,
        sha256_hex=sha256_hex,
        width=width,
        height=height,
        object_path=object_path,
    )
