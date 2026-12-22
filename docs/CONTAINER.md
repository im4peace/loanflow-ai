# Local container (optional, SIMULATED demo)

**Untested in this repository:** Docker was not available when this was written, so the image has not been built or run here.
`tests/unit/test_decision_inputs.py` only checks the files statically. Treat the first build as unverified.

Properties: non-root (uid 10001); hash-verified install from `requirements-app.lock`; no credentials in the image or compose file
(random demo passwords are generated into the named volume on first start); UI published on host `127.0.0.1:8501` only; the API
listens on container loopback and is not published; mock LLM, no key read; read-only root filesystem, all capabilities dropped,
`no-new-privileges`; healthcheck on UI and API. The base image tag (`python:3.12-slim`) is not digest-pinned.

```
docker compose up --build        # start; then open http://127.0.0.1:8501
docker compose exec loanflow cat /data/demo_credentials.txt   # local-only demo logins
docker compose down              # stop (keeps the data volume)
docker compose down -v           # stop and delete all demo data
```
Streamlit binds `0.0.0.0` *inside* the container because a published port cannot reach a loopback listener; this is safe only
because compose publishes on host loopback. Do not change the port mapping or deploy this publicly.
