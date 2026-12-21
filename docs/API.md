# API

All requests except health and the studio require `Authorization: Bearer <operator key>` in authenticated mode. Run behind TLS, never send keys in query strings. `Content-Type: application/json` for POST. All duration inputs are integer 10–300 seconds.

- `GET /api/health`: capability/configuration flags, version and storage type; configuration is not proof of provider availability.
- `POST /api/scan` body `{"url":"https://github.com/CodesbyFebin/Codeo-","duration":30}` or explicitly labelled `{"fixture":true,"duration":30}`: repository metadata, evidence fields, storyboard.
- `POST /api/render`: same fields, plus optional `engine: "pan"|"fade"|"blender"`, `narration: "none"|"flite"|"sarvam"`, `language: "en-IN"|"ml-IN"|...`, `ai: boolean`, `webm: boolean`. 202 with durable job ID.
- `GET /api/jobs`: own history.
- `GET /api/jobs/{id}`: job status and result (including duration, codec, size, SHA-256); completed jobs include URLs.
- `GET /api/jobs/{id}/download/{kind}`: mp4, webm (optional), srt, json, png, receipt; owner only.
- `DELETE /api/jobs/{id}`: remove completed/failed job and files.

Status codes: 400 malformed input; 401 authentication required; 403 origin blocked; 404 absent/not owned; 409 not ready; 429 capacity/rate limit; 503 unavailable provider or engine. A failed render is reflected in persisted job status. A receipt verifies artifact bytes; it does not certify semantic truth.
