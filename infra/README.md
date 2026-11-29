# infra

Hosted deployment configuration lives here (Cloudflare Worker/Durable Object controller, queue and scheduler bindings, deployment scripts).

Status: placeholder. Per decision D31 in `docs/plan/DECISIONS.md`, authorised paid spend is zero and Cloudflare Containers requires Workers Paid, so the hosted route is re-decided with the owner before slice 5. Nothing here is deployed yet.

Local development and CI do not use this directory; see the root `README.md` and `docker-compose.yml`.
