# The investigation API

Step A7.2 of the new investigation system: `investigations.py` and `local_only.py` in `backend/app/api/`. It starts the [investigation service](SERVICE.md) with the app and hands requests to it.

> **For your own computer only.** There is no login. It is not approved for public use, and the tool processes are no sandbox: see [TOOL_RUNNER.md](TOOL_RUNNER.md). The frontend does not use this API yet.

## Endpoints

| Request | Answer |
|---|---|
| `POST /api/v1/investigations` with the form fields `file`, `mode`, `statements` | 202 and the case ID. The file is checked before this answer |
| `GET /api/v1/investigations/{case_id}` | 200 and the state |
| `GET /api/v1/investigations/{case_id}/report` | 200 and the report, or 409 while there is none |
| `POST /api/v1/investigations/{case_id}/cancel` | 200 and the state. Cancelling twice, or after the end, changes nothing |

`mode` is `media_only` (default), `claim`, `claims` or `question`. Send `statements` once for each claim, at most 10. Unknown fields are refused. That includes `external_services`: an investigation never contacts an external service.

```
curl -H "X-DeepGuard-Request: 1" -F "file=@photo.jpg" -F "mode=claim" -F "statements=Nobody edited this." http://localhost:8000/api/v1/investigations
```

In Windows PowerShell 5.1, write `curl.exe` instead of `curl`.

States, limits and deletion are described in [SERVICE.md](SERVICE.md). **Keep the case ID:** there is no list of cases, on purpose.

## Who may use it

Every request is checked before its body is read. All of these must hold. The answer to a refused upload comes at once. The rest of the upload is then read and thrown away, up to the size limit, because closing the connection earlier would reset it and could lose the answer:

| Check | Stops |
|---|---|
| The connection comes from this computer, without headers of a proxy or tunnel | Other computers, and a tunnel opened by mistake |
| `Host` is `localhost`, `127.0.0.1` or `[::1]` | DNS rebinding: a website that points its own name at your computer |
| `Origin`, if there is one, is a local page from the CORS list. Without one, the browser must not say that another site sent it | Other websites |
| `X-DeepGuard-Request: 1` on every `POST` | Hidden forms on other websites (CSRF). A browser asks before it sends such a header, and CORS refuses |

`FRONTEND_URL` and `CORS_ORIGINS` can open `/api/analyze` to a website. They never open this API to one. A local page on another port needs its address in `CORS_ORIGINS`.

After that, the case ID decides. It is random (122 bits), so it cannot be guessed. **Whoever has it can read and cancel that case**, so treat it like a password. The web server prints request addresses, and so case IDs, in its console.

### What this does not stop

- Other programs, and other users of the same computer. They can send any header.
- Browser extensions that may use `localhost`.
- A tunnel that hides itself: no proxy headers, and `localhost` as the host name.

## Errors

`{"detail": "a sentence", "code": "a_code"}`. Texts of exceptions, paths and the content of the request are never in it.

| Status | Code | Meaning |
|---|---|---|
| 400 | `file_refused` | The file or the text does not fit. `detail` says why |
| 403 | `not_local`, `host_refused`, `origin_refused`, `header_missing` | See above |
| 404 | `not_found` | Unknown, malformed or deleted case ID. They look the same |
| 409 | `queued`, `running`, `cancelling`, `failed`, `interrupted`, `unreadable`, `no_report` | No report, and why |
| 422 | `invalid_request` | Fields are missing, unknown or repeated |
| 503 | `queue_full`, `check_not_started` | Try again. `Retry-After` is 60 seconds |
| 503 | `unavailable` | The service is off, stopping, could not start, or another backend uses the folder |

Errors without a code: 400 for a file over the size limit or a body that is no valid form, 405 for a wrong method, 429 after 20 uploads in a minute (`error` instead of `detail`), and 500 with a reference that also stands in the log.

## What a report leaves out

The fields are named one by one in `investigations.py`. A new field stays private until somebody adds it there. Left out are tool fingerprints, hashes and times of trace events, file names of our documentation, and what the planner proposed before the validator decided.

The report does contain text from the file (`untrusted_text`), the SHA-256 of the file and your own words. Show `untrusted_text` only as plain text.

## Starting and stopping

- The service starts with the app and continues unfinished cases. If it cannot start, the app runs without it and the log says why.
- `INVESTIGATIONS_ENABLED=false` switches it off.
- Stopping the app waits up to 45 s for a running tool. Cases are paused, not cancelled.
- Use one server process. With `uvicorn --workers 2`, only one of them gets the storage folder, and the other answers 503.
- If the connection is already closed when an upload was accepted, that case is cancelled, because nobody learned its ID.

## Known limits

- The web server stores an upload in a temporary file before the service can say that the queue is full. The size limit holds, but the whole file is sent first.
- In Docker, requests arrive from the address of the network bridge, not from this computer. So this API refuses them. That stays until the container is hardened (A7.4).
- **`/api/analyze` has none of these checks.** It works as before. Another website can make your browser send it a file of its own, and name external services for it. It cannot read the answer, but it can use up your provider quota.
