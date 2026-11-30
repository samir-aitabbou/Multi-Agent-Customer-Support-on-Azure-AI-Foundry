# ContosoPay — Developer API guide (v2)

Base URL: `https://api.contosopay.example/v2`

## Authentication
- Every request uses an API key in the `Authorization: Bearer <key>` header.
- Keys are created in **Settings → Developers → API keys** (role Developer or Admin).
- **Key rotation without downtime**: create a new key, deploy it to your integration, verify traffic, then revoke the old key. Both keys work in parallel until the old one is revoked.
- Keys created **before 2026-10-01** use the legacy format; they keep working but should be rotated.

## Errors
| Code | Meaning | What to do |
|---|---|---|
| 400 | Invalid request body | Check required fields in the request |
| 401 | Missing or invalid key | Check the `Authorization` header |
| 403 | Key valid but not allowed for this action | Check the key's scopes (e.g. `invoices:write`); check the status page for incidents |
| 404 | Resource not found | Check the identifier |
| 429 | Rate limit exceeded | Retry with exponential backoff and honor the `Retry-After` header; see plan limits |
| 5xx | Server error | Retry with backoff; check the status page |

## Pagination
List endpoints (`GET /invoices`, `GET /payments`) are paginated: `limit` (max 100) and `cursor`.
Use the `next_cursor` value from each response. Do **not** request more than 100 items per page — large unpaginated requests can time out.

## Webhooks
- Each event has a unique `id`. **Deliveries are at-least-once**: the same event can be delivered more than once. Make your handler **idempotent** by storing processed event ids.
- **Signature**: header `ContosoPay-Signature` = HMAC-SHA256 of the raw body with your webhook secret. Compute it on the **raw** request body (not re-serialized JSON). SDK v3 changed the default header name; update your validation if you upgraded the SDK.
- Delivery delays are reported on the status page.

## Status page
Current incidents are published at `https://status.contosopay.example` and are available to support agents through the Incidents tool.
