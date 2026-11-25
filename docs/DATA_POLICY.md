# Política de Tratamiento de Datos Personales - KoraFin

**Vigente desde**: 2026-11-25  
**Versión**: 1.0  
**Responsable**: KoraFin Team  
**Contacto**: privacy@korafin.local

---

## 1. Marco normativo

Esta política cumple con la **Ley 1581 de 2012** (Régimen General de Protección de Datos Personales en Colombia) y su Decreto Reglamentario 1377 de 2013, así como con las guías de la Superintendencia de Industria y Comercio (SIC).

---

## 2. Datos recolectados

| Categoría | Datos | Finalidad | Base legal |
|-----------|-------|-----------|------------|
| Identificación | Email (Google OAuth), `user_id` (UUID) | Autenticación, aislamiento de datos | Consentimiento + Ejecución contrato |
| Financieros | Gastos, ingresos, presupuestos, categorías | Funcionalidad core (registro, análisis) | Consentimiento + Ejecución contrato |
| Comprobantes | Imágenes (facturas, pantallazos Nequi), OCR extraído | Escáner IA, verificación | Consentimiento explícito (Habeas Data) |
| Técnicos | IP hasheada (auditoría), user-agent, timestamps | Seguridad, auditoría, prevención fraude | Interés legítimo (Art. 7.3 Ley 1581) |
| Preferencias | Tema (claro/oscuro), modo privado | UX | Consentimiento |

**No se recolectan**: Números completos de tarjeta/cuenta, PINs, claves bancarias, ubicación GPS precisa, contactos, micrófono/cámara (solo captura puntual iniciada por usuario).

---

## 3. Tratamiento y almacenamiento

- **Supabase (EE.UU./UE según región)**: PostgreSQL + Auth + Storage. Datos encriptados en tránsito (TLS 1.2+) y en reposo (AES-256).
- **Render (EE.UU.)**: Contenedor efímero, sin persistencia local. Logs solo stdout/stderr.
- **Google Gemini (EE.UU.)**: Solo imágenes de comprobantes enviadas para OCR. No se almacena en Google (política de retención 0 días para API). Ver `GEMINI_DAILY_QUOTA`.
- **RLS (Row Level Security)**: Cada usuario solo accede a sus filas (`user_id = auth.uid()`). Aislamiento a nivel base de datos.
- **Retención**: 
  - Datos financieros: mientras la cuenta esté activa + 5 años (requisito contable Art. 28 C. Comercio)
  - Comprobantes: 90 días (luego borrado automático)
  - Auditoría: 2 años (hash IP, sin datos sensibles)
  - Backups Supabase: 7 días (point-in-time recovery)

---

## 4. Derechos del titular (Ley 1581, Arts. 8-9)

| Derecho | Cómo ejercerlo en KoraFin |
|---------|---------------------------|
| **Acceso** | Cuenta → Exportar mis datos (JSON Habeas Data) |
| **Rectificación** | Editar gasto/categoría en la app |
| **Supresión** | Cuenta → Eliminar mi cuenta permanentemente (borra todo) |
| **Oposición** | Desactivar escáner IA, no usar comparador |
| **Portabilidad** | Exportar JSON + Excel mensual |
| **Revocar consentimiento** | Cerrar sesión en todos los dispositivos / Borrar cuenta |

Plazo de respuesta: **15 días hábiles** (Art. 14 Decreto 1377).

---

## 5. Transferencia internacional

Datos procesados en servidores de **Supabase** (AWS, región configurada) y **Render** (AWS/GCP). Google Gemini para OCR (solo imagen → texto, sin almacenamiento).

Cláusulas contractuales tipo (SCC) incluidas en DPA de Supabase y Render.
El titular acepta la transferencia al registrarse (consentimiento informado en checkbox Habeas Data).

---

## 6. Medidas de seguridad (Art. 17 Ley 1581)

- Cifrado TLS 1.2+ en todas las comunicaciones
- JWT RS256/ES256 (JWKS rotado por Supabase)
- RLS FORCE en todas las tablas
- Rate limiting, CSP estricta, cabeceras de seguridad
- Contenedor non-root, healthcheck, sin secrets en imagen
- Auditoría de accesos (IP hasheada con salt rotativo)
- `pip-audit`, `bandit`, `gitleaks` en CI/CD
- Backup automático Supabase (7 días PITR)

---

## 7. Encargados del tratamiento

| Encargado | Servicio | Ubicación | DPA/SCC |
|-----------|----------|-----------|---------|
| Supabase Inc. | DB + Auth + Storage | EE.UU./UE | Sí |
| Render Inc. | Hosting contenedor | EE.UU. | Sí |
| Google LLC | Gemini Vision API | EE.UU. | Sí (API Terms) |

---

## 8. Notificación de brechas

En caso de brecha de seguridad (acceso no autorizado a datos personales):
1. Evaluar alcance en < 24h
2. Notificar a SIC si hay riesgo para derechos (Art. 20 Decreto 1377)
3. Notificar a titulares afectados en < 72h
4. Documentar en registro de incidentes
5. Rotar claves afectadas (ver KEY_ROTATION.md)

---

## 9. Contacto y reclamos

**Delegado de Protección de Datos**: privacy@korafin.local  
**Autoridad de control**: Superintendencia de Industria y Comercio (SIC) - www.sic.gov.co
