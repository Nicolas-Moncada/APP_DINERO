"""Script de verificacion de aislamiento RLS real en Supabase con dos usuarios.

Uso:
    $env:SUPABASE_TEST_URL = "https://<tu-proyecto>.supabase.co"
    $env:SUPABASE_TEST_ANON_KEY = "<anon-key>"
    $env:SUPABASE_TEST_JWT_A = "<jwt-usuario-a>"
    $env:SUPABASE_TEST_JWT_B = "<jwt-usuario-b>"
    python scripts/verify_real_rls.py
"""

from __future__ import annotations

import os
import sys

import pytest


def main() -> int:
    required = (
        "SUPABASE_TEST_URL",
        "SUPABASE_TEST_ANON_KEY",
        "SUPABASE_TEST_JWT_A",
        "SUPABASE_TEST_JWT_B",
    )
    missing = [var for var in required if not os.getenv(var)]
    if missing:
        print(f"Faltan variables de entorno para la prueba real de RLS: {', '.join(missing)}")
        return 2
    return pytest.main(["tests/test_rls_isolation.py", "-k", "test_integracion_real_supabase_rls_dos_usuarios", "-v"])


if __name__ == "__main__":
    sys.exit(main())
