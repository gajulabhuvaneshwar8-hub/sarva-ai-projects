# SarvaAI Isolated Code Sandbox Service

## Security Design

The sandbox worker runs in a **separate hardened container** — never inside the FastAPI process and never using `exec()`, `eval()`, or host `subprocess`.

- **No network egress:** Deploy on a Docker network with `internal: true` (zero outbound internet).
- **Non-root user:** `uid/gid 10002:10002`, `/usr/sbin/nologin`.
- **Read-only filesystem:** Root FS is read-only; writable space is limited to `16 MB` `tmpfs` `/tmp`.
- **Privilege restrictions:** `--cap-drop ALL`, `--security-opt no-new-privileges`.
- **Resource limits:** CPU (`0.5` cores), RAM (`256 MB`), PIDs (`32`), wall-clock timeout (`10 s`), stdout/stderr truncation (`64 KB`), `RLIMIT_AS`, `RLIMIT_CPU`, `RLIMIT_FSIZE`, `RLIMIT_NOFILE`, `RLIMIT_CORE=0`, `RLIMIT_NPROC`.
- **Secret isolation:** Child processes run `python -I -S` with an empty sanitized environment (zero backend/DB/API credentials).
- **Automatic cleanup:** Ephemeral temporary directory deleted immediately in `finally`.

> **Production advisory:** For hostile multi-tenant public workloads, run sandbox containers under **gVisor (`runsc`)**, **Firecracker microVMs**, or **Kata Containers** for kernel-level isolation beyond standard Docker namespaces.

## Deployment

```powershell
# Start isolated sandbox container
docker compose -f docker-compose.sandbox.yml up --build -d
```

Configure `backend/.env`:

```env
SANDBOX_SERVICE_URL=http://sarvaai-code-sandbox:8080
SANDBOX_AUTH_TOKEN=<strong-random-shared-secret>
SANDBOX_TIMEOUT_SECONDS=10
SANDBOX_MAX_MEMORY_MB=256
SANDBOX_MAX_OUTPUT_BYTES=65536
```

Do **not** expose port `8080` publicly. Only the FastAPI backend should reach the sandbox over the internal network.
