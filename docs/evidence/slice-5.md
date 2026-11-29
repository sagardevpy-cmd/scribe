# Slice 5 evidence — release and deployment (in progress)

## Hosted Neon (project wild-waterfall-79026960, PostgreSQL 18.7, us-east-2)

| Check | Result |
|---|---|
| `python -m app.migrate` as scribe_owner | heads 0002_voice, 0003_accounting, 0004_documents, 0005_channels applied; grants applied |
| Runtime role | `scribe_app`: rolsuper false, rolbypassrls false |
| RLS | 49/49 public tables with workspace_id have ENABLE + FORCE RLS; unscoped `select count(*) from party` = 0 |
| App + worker against Neon (local processes) | /api/ready ready, worker heartbeat healthy |
| Golden money flow over the API on Neon | gross 1322000, fee 79300, labour 20000, recovery 200000, net 1022700; Salim 1472000 after ₹5,000 |
| Voice on Neon (synthetic TTS clip) | Sarvam saaras:v4 → Gemini/ADK sale draft 12 × ₹340 credit; confirm R-0002, replay same receipt; Salim 408000; stock 28 |

Note: the local macOS resolver intermittently failed getaddrinfo for the Neon host while dig resolved it; local runs used libpq `hostaddr` with the hostname kept for TLS/SNI. Hosted deployment resolves normally.
