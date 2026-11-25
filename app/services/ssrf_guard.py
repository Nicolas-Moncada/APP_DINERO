"""Protecciones anti-SSRF para llamadas salientes e imagenes del comparador de precios."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
from typing import Any
from urllib.parse import urljoin, urlparse

from fastapi import status
import httpx

from app.core.errors import AppError


logger = logging.getLogger("korafin.ssrf")


def is_public_ip(ip_str: str) -> bool:
    """Verifica que la IP sea globalmente enrutable (bloquea privadas, loopback, metadata y reservadas)."""
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False

    # Desenvolver IPv4 mapeada dentro de IPv6 (ej. ::ffff:127.0.0.1 o ::ffff:169.254.169.254)
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped

    if (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
        or not addr.is_global
    ):
        return False

    # Bloqueo explicito del rango metadata cloud 169.254.0.0/16 y CGNAT 100.64.0.0/10
    if isinstance(addr, ipaddress.IPv4Address):
        if addr in ipaddress.ip_network("169.254.0.0/16"):
            return False
        if addr in ipaddress.ip_network("100.64.0.0/10"):
            return False

    return True


def validate_outbound_url(raw_url: str, *, allowed_hosts: set[str]) -> str:
    """Valida esquema HTTPS, ausencia de credenciales y host en allowlist exacta."""
    clean = raw_url.strip()
    parsed = urlparse(clean)
    if parsed.scheme.lower() != "https":
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="ssrf_blocked",
            message="Solo se permiten destinos HTTPS verificados.",
        )
    if parsed.username or parsed.password:
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="ssrf_blocked",
            message="URL rechazada por contener credenciales.",
        )
    if parsed.port not in (None, 443):
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="ssrf_blocked",
            message="Puerto no permitido en destino externo.",
        )
    hostname = (parsed.hostname or "").lower()
    if not hostname or hostname not in allowed_hosts:
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="ssrf_blocked",
            message="Dominio externo fuera de la lista permitida.",
        )
    return clean


async def resolve_and_verify_public_ips(hostname: str, port: int = 443) -> list[str]:
    """Resuelve DNS y bloquea si alguna IP pertenece a redes privadas, loopback o metadata."""
    try:
        records = await asyncio.to_thread(
            socket.getaddrinfo,
            hostname,
            port,
            type=socket.SOCK_STREAM,
        )
    except socket.gaierror as exc:
        raise AppError(
            status_code=status.HTTP_502_BAD_GATEWAY,
            code="store_dns_error",
            message="No fue posible resolver el dominio de la tienda.",
        ) from exc

    ips: list[str] = []
    for _family, _socktype, _proto, _canonname, sockaddr in records:
        ip_str = str(sockaddr[0])
        if not is_public_ip(ip_str):
            logger.warning("SSRF bloqueado: host %s resolvio a IP no publica", hostname)
            raise AppError(
                status_code=status.HTTP_403_FORBIDDEN,
                code="ssrf_blocked",
                message="Destino externo bloqueado por politica anti-SSRF.",
            )
        if ip_str not in ips:
            ips.append(ip_str)

    if not ips:
        raise AppError(
            status_code=status.HTTP_502_BAD_GATEWAY,
            code="store_dns_error",
            message="Sin direcciones IP validas para la tienda.",
        )
    return ips


def validate_safe_image_url(raw_url: str | None, *, allowed_image_hosts: set[str]) -> str | None:
    """Acepta imagenes unicamente por HTTPS y desde dominios CDN permitidos."""
    if not raw_url:
        return None
    clean = raw_url.strip()
    if len(clean) > 500:
        return None
    parsed = urlparse(clean)
    if parsed.scheme.lower() != "https":
        return None
    if parsed.username or parsed.password or parsed.port not in (None, 443):
        return None
    hostname = (parsed.hostname or "").lower()
    if hostname not in allowed_image_hosts:
        return None
    return clean


class SafeStoreHttpClient:
    """Cliente HTTP endurecido: timeout, limite de tamano, redirecciones validadas y concurrencia."""

    def __init__(
        self,
        *,
        allowed_hosts: set[str],
        timeout_seconds: float,
        max_response_bytes: int,
        max_concurrency: int,
        user_agent: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._allowed_hosts = {h.lower() for h in allowed_hosts}
        self._timeout_seconds = timeout_seconds
        self._max_response_bytes = max_response_bytes
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._user_agent = user_agent
        self._transport = transport

    async def get_bytes(self, url: str, *, params: dict[str, str] | None = None) -> bytes:
        current_url = validate_outbound_url(url, allowed_hosts=self._allowed_hosts)
        current_params = params

        async with self._semaphore:
            client_kwargs: dict = {
                "follow_redirects": False,
                "timeout": httpx.Timeout(self._timeout_seconds, connect=3.0),
                "headers": {
                    "User-Agent": self._user_agent,
                    "Accept": "application/json",
                },
            }
            if self._transport is not None:
                client_kwargs["transport"] = self._transport

            async with httpx.AsyncClient(**client_kwargs) as client:
                for _hop in range(3):
                    parsed = urlparse(current_url)
                    request_url = current_url
                    req_headers: dict[str, str] = {}
                    req_extensions: dict[str, Any] = {}
                    if self._transport is None:
                        ips = await resolve_and_verify_public_ips(parsed.hostname or "", 443)
                        # Pinning a la IP publica ya verificada (evita DNS rebinding al abrir socket)
                        pinned_ip = ips[0]
                        ip_host = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
                        path_part = parsed.path or "/"
                        if parsed.query:
                            path_part = f"{path_part}?{parsed.query}"
                        request_url = f"https://{ip_host}{path_part}"
                        req_headers["Host"] = parsed.netloc
                        req_extensions["sni_hostname"] = parsed.hostname or ""

                    async with client.stream(
                        "GET",
                        request_url,
                        params=current_params,
                        headers=req_headers,
                        extensions=req_extensions,
                    ) as resp:
                        current_params = None
                        if resp.status_code in {301, 302, 303, 307, 308}:
                            location = resp.headers.get("location")
                            if not location:
                                raise AppError(
                                    status_code=status.HTTP_502_BAD_GATEWAY,
                                    code="store_redirect_error",
                                    message="Redireccion invalida de la tienda.",
                                )
                            next_url = urljoin(current_url, location)
                            current_url = validate_outbound_url(
                                next_url,
                                allowed_hosts=self._allowed_hosts,
                            )
                            continue

                        if resp.status_code >= 400:
                            raise AppError(
                                status_code=status.HTTP_502_BAD_GATEWAY,
                                code="store_http_error",
                                message="La tienda no respondio correctamente.",
                            )

                        content_len_raw = resp.headers.get("content-length")
                        if content_len_raw:
                            try:
                                if int(content_len_raw) > self._max_response_bytes:
                                    raise AppError(
                                        status_code=status.HTTP_502_BAD_GATEWAY,
                                        code="store_response_too_large",
                                        message="La respuesta de la tienda supera el limite seguro.",
                                    )
                            except ValueError:
                                pass

                        chunks: list[bytes] = []
                        total = 0
                        async for chunk in resp.aiter_bytes(chunk_size=16384):
                            total += len(chunk)
                            if total > self._max_response_bytes:
                                raise AppError(
                                    status_code=status.HTTP_502_BAD_GATEWAY,
                                    code="store_response_too_large",
                                    message="La respuesta de la tienda excede el tamano permitido.",
                                )
                            chunks.append(chunk)
                        return b"".join(chunks)

        raise AppError(
            status_code=status.HTTP_502_BAD_GATEWAY,
            code="store_too_many_redirects",
            message="Demasiadas redirecciones externas.",
        )
