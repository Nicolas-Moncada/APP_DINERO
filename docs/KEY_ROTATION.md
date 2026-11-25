# Rotación de Claves y Procedimiento de Emergencia - KoraFin

## Claves gestionadas

| Clave | Dónde se usa | Rotación | Responsable |
|-------|--------------|----------|-------------|
| `SUPABASE_ANON_KEY` | Frontend + Backend (JWT validation) | 90 días / tras fuga | DevOps |
| `SUPABASE_SERVICE_ROLE_KEY` | Backend only (borrado total cuenta) | 90 días / tras fuga | DevOps |
| `GEMINI_API_KEY` | Backend (Gemini Vision OCR) | 90 días / tras fuga / cuota agotada | DevOps |
| `AUDIT_HASH_SALT` | Backend (hash IP auditoría) | 180 días / tras fuga | DevOps |
| `SUPABASE_JWT_SECRET` | Solo si HS256 legacy | 90 días / tras fuga | DevOps |
| TLS Cert (Render) | HTTPS | Auto (Let's Encrypt/Render) | Render |

---

## Procedimiento de rotación programada

### 1. SUPABASE_ANON_KEY + SUPABASE_SERVICE_ROLE_KEY
1. En Supabase Dashboard → Settings → API → Regenerate keys
2. **Primero**: Actualizar `SUPABASE_ANON_KEY` en Render (Environment Variables)
3. **Luego**: Actualizar `SUPABASE_SERVICE_ROLE_KEY` en Render (Secrets)
4. Verificar: login Google OAuth funciona, `/healthz` 200, crear gasto OK
5. Invalidar sesiones existentes (opcional): Supabase → Authentication → Sessions → Revoke All

### 2. GEMINI_API_KEY
1. En Google AI Studio → Get API Key → Create new key
2. Actualizar `GEMINI_API_KEY` en Render (Secrets)
3. Verificar: escanear factura/pantallazo Nequi funciona
4. Revocar clave antigua en Google AI Studio

### 3. AUDIT_HASH_SALT
1. Generar nuevo: `python -c "import secrets; print(secrets.token_hex(32))"`
2. Actualizar en Render (Environment Variables)
3. **Nota**: Invalida hashes de IP previos en tabla `auditoria`. No afecta datos de usuario.

### 4. SUPABASE_JWT_SECRET (solo HS256 legacy)
1. Generar nuevo secreto >=32 chars: `python -c "import secrets; print(secrets.token_urlsafe(48))"`
2. Actualizar en Supabase (Settings → API → JWT Secret) y Render (Secrets)
3. **Impacto**: Invalida **todos** los JWT activos → usuarios deben re-logear

---

## Procedimiento de emergencia (fuga de clave)

### Si se filtra `GEMINI_API_KEY` o `SUPABASE_SERVICE_ROLE_KEY`:
1. **Inmediato** (minutos): Rotar clave en proveedor (Google AI Studio / Supabase)
2. **Inmediato**: Actualizar secret en Render
3. **En < 1 hora**: Verificar funcionamiento (healthz, escaneo, borrado cuenta)
4. **En < 4 horas**: Revisar logs de uso anómalo (Google Cloud / Supabase Dashboard)
5. **En < 24 horas**: Notificar a usuarios si hubo acceso a datos (ver DATA_POLICY.md)
6. **En < 72 horas**: Reportar a SIC si aplica (Ley 1581 Art. 20)

### Si se filtra `SUPABASE_ANON_KEY`:
1. Rotar en Supabase → Actualizar en Render
2. Forzar re-login de todos los usuarios (Supabase → Revoke All Sessions)
3. Verificar: login funciona, datos aislados por RLS

### Si se filtra `AUDIT_HASH_SALT`:
1. Rotar salt (generar nuevo)
2. Actualizar en Render
3. **Impacto**: Auditoría previa no verificable. No expone datos de usuario.

---

## Backups

| Qué | Dónde | Frecuencia | Retención | Recuperación |
|-----|-------|------------|-----------|--------------|
| DB Supabase | Supabase (PITR) | Continuo | 7 días | Point-in-time restore |
| Schema + RLS | Git (supabase/schema.sql) | Cada commit | Permanente | `psql -f schema.sql` |
| Config Render | render.yaml + Env vars doc | Cada cambio | Permanente | Manual |
| Claves rotadas | 1Password / Bitwarden / Vault | Cada rotación | 1 año | Manual |

### Test de restauración (trimestral)
1. Crear proyecto Supabase temporal
2. Ejecutar `schema.sql`
3. Restaurar backup PITR de hace 24h
4. Verificar: RLS activo, datos consistentes, login OK

---

## Checklist de rotación

- [ ] Clave nueva generada y guardada en gestor de secretos
- [ ] Clave antigua revocada en proveedor
- [ ] Variable/Secret actualizado en Render
- [ ] Healthcheck `/healthz` → 200
- [ ] Flujo crítico verificado (login, gasto, escaneo, exportar, borrar)
- [ ] Logs sin errores de auth
- [ ] Documentado en bitácora de rotaciones (fecha, clave, responsable)
