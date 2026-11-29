# External inputs and credential handling

Do not paste keys into project documentation, tracked files, test fixtures, screenshots or ordinary logs. Read secrets only from private local environment/deployment secret stores. .env.example contains placeholders.

Ask once for missing fields in a compact checklist. Continue independent implementation with adapters and clearly labelled mocks; never mark a blocked real integration as passed.

| Input | Why needed | Minimum owner action |
|---|---|---|
| Gemini key/model access | Actual ADK interpretation | Configure GEMINI_API_KEY; verify accessible tested model |
| Sarvam key/credits | Actual speech transcription | Configure SARVAM_API_KEY and test candidate saaras:v4 |
| SMS provider | Independent phone OTP login | Choose/provide supported account, sender/template or Verify service and authorized test phone |
| Neon | Hosted durable records/sessions/jobs | Provide application + migration connections with appropriate roles/SSL; select project/region |
| Cloudflare | Containers, Worker, Queues, R2 and HTTPS | Confirm existing plan/account access and budget limits; provide scoped deployment authentication |
| R2 | Private original audio/PDFs | Select private bucket/credentials or account authorization for its scoped creation |
| Meta | Real optional WhatsApp channel | Provide app/WABA/service-number IDs, app secret, authorized token, verify-token configuration and eligible test recipient |
| Public service number | Real non-test recipient flow | Owner-controlled eligible number; perform any required OTP/PIN step privately |
| Language audio | Actual-speaker evaluation | Consented representative Hindi/Hinglish, Telugu, Tamil, Marathi, Punjabi and Bengali samples |
| Optional TTS/delivery | Read-out and direct farmer send | Enable explicitly, choose provider/language and confirmed recipient/permission |

A service's developer test number may suffice for early integration but does not prove public service-number readiness. Avoid changing/deleting/migrating an existing personal WhatsApp account as a shortcut.
Do not activate paid resources or spend beyond a concrete authorized limit. Existing account access must be verified.
Application implementers can finish local code/tests while these inputs are pending. Full live acceptance/deployment remains blocked until required inputs are available and tested.
