# Exposure — Stage 1

Build and start (no manual setup; state persists in the `/data` volume):

```sh
docker build -t exposure-stage1 stage-1
docker run --rm -e PORT=8080 -p 8080:8080 -v exposure-data:/data exposure-stage1
curl http://localhost:8080/health
```

Local (without Docker): `pip install -r stage-1/requirements.txt && cd stage-1 && DATA_DIR=./data uvicorn app.main:app --port 8080 --workers 1`

Unit tests: `cd stage-1 && python -m unittest discover -s tests_unit -t .`

Storage: SQLite (WAL, synchronous=FULL) at `$DATA_DIR/exposure.db`. Every accepted
mutation and every stored idempotent response is committed in one transaction before
the response is sent; state is rebuilt by replaying the log at start-up.
