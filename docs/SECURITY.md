# Urban Integrated Municipal ERP — Security Policy & Architecture

This page describes what the code enforces today. Where the target design (Keycloak, PostgreSQL row-level security, component
permissions everywhere) is not built yet, it says so under "Not built yet".

---

## 1. Sign-in and tokens

- **Sign-in**: `POST /api/v1/auth/signin` checks the password (PBKDF2-HMAC-SHA256, 100,000 rounds) and issues an HS256 JWT signed
  with `JWT_SECRET_KEY`. Tokens last `ACCESS_TOKEN_EXPIRE_MINUTES` (480 by default) and carry the user's role, home city
  (`tenant_id`) and the cities or state they may work in (`tenant_scope`, from the user directory).
- **Signing key**: outside development the service refuses to start without `JWT_SECRET_KEY` (use 32+ random characters). In
  development a random key is made on first start and kept in `backend/services/core_service/.dev-jwt-secret` (git ignores it).
- **Sign-up**: `POST /api/v1/auth/signup` creates **citizen** accounts only, in a city that exists, with a password of 8+ characters.
  Staff accounts are made by a platform administrator in Identity & Access Management; there is no default password (an account
  made without one cannot sign in until an administrator sets one with Reset password).
- **No token, no access**: every staff API needs a token. The old development shortcut (no token = super admin) is gone. For
  local experiments only, `AUTH_DEV_BYPASS=true` with `ENVIRONMENT=development` lets a call with no token act as the demo revenue
  officer (never an administrator) and reads Keycloak tokens unchecked while Keycloak is down. Never set it on a server.
- **Demo accounts**: the accounts in the README exist only in development. On a server, `BOOTSTRAP_ADMIN_EMAIL` and
  `BOOTSTRAP_ADMIN_PASSWORD` (12+ characters) create the first platform administrator once; remove them afterwards.
- **Browser origins**: only the origins in `CORS_ORIGINS` (comma separated) may call the API from a browser. `*` is ignored.
- **Document and Aadhaar keys**: printed Property Tax and Water documents are signed with `PTX_DOCUMENT_SECRET` /
  `WATER_DOCUMENT_SECRET` (falling back to `JWT_SECRET_KEY`, then a key made from the running service's key). Aadhaar numbers are
  stored as salted hashes; outside development `PTX_AADHAAR_SALT` must be set or the service will not start.

---

## 2. Which state or city a request may touch

1. **Application layer (FastAPI dependencies)** — `get_current_tenant` in `app/core/auth.py`:
   - The `X-Tenant-ID` header chooses the state or city being worked in, but only within what the user may reach:
     a platform administrator (`super_admin`) anywhere; a state officer their state, its cities and the statewide view (`ALL`);
     a city officer or citizen their own city (and their state's code, which the console's frame sends for some calls).
     Anything else is refused with 403.
   - `ensure_tenant_access(db, user, code)` applies the same rule to a state or city named in a URL or body (ULB, zone, ward and
     tenant lifecycle endpoints).
   - Every query on municipal data filters by `tenant_id`, as before.
2. **Level 0 administration console** — tenants, ULBs, lifecycle, IAM, module catalogue, subscriptions, delegation, security,
   audit vault, fleet and backup endpoints require the `super_admin` role (`require_platform_admin`). A state director may still
   add and change cities of their own state. `system_admin` is a city's module administrator, not a platform role.
3. **Cache layer (Redis key scoping)** — keys are prefixed by tenant: `stats:tenant:{tenant_id}:sub:{sub_tenant_id}:{resource}`.

---

## 3. Permissions inside a module

- Property Tax, Water, Finance and Trade Licences check named permissions per action (`ctx.require("...")`), with per-city
  overrides edited in the permission matrix. Grievance & RTI, Fire NOC and Building Permissions check staff roles per action.

---

## 4. Not built yet

- **PostgreSQL row-level security**: the RLS policy screens store and describe policies; no policy is applied to the database.
  Isolation today rests on the application layer above.
- **Component permissions everywhere**: `{MODULE}-{COMPONENT}:{ACTION}` keys and a shared `@require_component` guard are the target;
  today each module checks its own permissions as described in section 3.
- **Keycloak sign-in**: Keycloak runs in docker-compose and its RS256 tokens are accepted, but the console signs in with the API's
  own `/auth/signin`.
- **Token revocation**: a token stays valid until it expires; shorten `ACCESS_TOKEN_EXPIRE_MINUTES` if needed.

---

## 5. Audit logging & data protection

- Each module records state changes with who, when and what changed in its own history tables.
- Sensitive citizen data is masked in screens (Aadhaar last 4 digits only).
