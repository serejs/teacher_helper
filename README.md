# Teacher Helper

## Stack

- **Backend**: Python 3.13, Flask
- **Vector DB**: ChromaDB (semantic search)
- **Frontend**: HTML5 + Jinja2, CSS3, JS

## Requirements

- Docker and Docker Compose
- For local development: Python 3.11+

## Quick Start

### Configure environment variables

```bash
cp example.env .env
```

Contents of `.env` (defaults match the Docker Compose configuration):

```env
CHROMA_HOST=chromadb
CHROMA_PORT=8000
CHROMA_COLLECTION=teacher_helper
```

### Run with Docker Compose

```bash
docker compose up --build
```

The application will be available at: [http://localhost:5000](http://localhost:5000)

## Build Scripts

### Build and Run

```bash
# Build images and start all services
docker compose up --build

# Run in detached mode
docker compose up --build -d

# Start without rebuilding
docker compose up -d
```

### Service Management

```bash
# Stop all services
docker compose down

# Stop and remove volumes
docker compose down -v

# Restart a specific service
docker compose restart server

# View logs
docker compose logs -f
docker compose logs -f server
docker compose logs -f chromadb
```

### Rebuild After Changes

```bash
# Rebuild only the application image
docker compose build server

# Rebuild without cache
docker compose build --no-cache server

# Rebuild and restart
docker compose up --build -d
```

## Testing

The `scripts/test_chroma.py` script verifies the application's integration with ChromaDB:

| Check | Description |
|---|---|
| Heartbeat | REST request to ChromaDB `/api/v2/heartbeat` |
| Python client | Connect and retrieve the collection |
| ONNX model | Initialize `all-MiniLM-L6-v2`, verify vector dimensions (384) |
| Upsert / query | Write, search, and delete a test document |
| FB2 indexing | Parse chapters and load into ChromaDB (if a file is present) |

### Running

```bash
# ChromaDB must be running:
docker compose up chromadb -d

# Basic test:
CHROMA_HOST=localhost CHROMA_PORT=8000 CHROMA_COLLECTION=teacher_helper \
  python scripts/test_chroma.py

# With a specific FB2 file test:
python scripts/test_chroma.py --fb2 src/uploads/book.fb2
```

## Local Development (without Docker)

### Install dependencies

```bash
pip install -r requirements.txt
```

### Run ChromaDB separately

```bash
docker run -d \
  --name chromadb \
  -p 8000:8000 \
  -e IS_PERSISTENT=TRUE \
  ghcr.io/chroma-core/chroma:1.0.11.dev29
```

### Run the Flask application

```bash
# Set environment variables for local ChromaDB connection
export CHROMA_HOST=localhost
export CHROMA_PORT=8000
export CHROMA_COLLECTION=teacher_helper

python src/app.py
```

The application will start at [http://localhost:5000](http://localhost:5000) in debug mode.

## Project Structure

```
teacher_helper/
├── Dockerfile              # Python application image
├── docker-compose.yml      # Service orchestration
├── requirements.txt        # Python dependencies
├── example.env             # Environment variable template
├── scripts/
│   └── test_chroma.py      # Health check script
└── src/
    ├── app.py              # Main Flask application
    ├── chroma.py           # ChromaDB client (lazy initialization)
    ├── static/             # CSS and JavaScript
    └── templates/          # HTML templates (Jinja2)
```

## Docker Compose Services

| Service    | Port | Description              |
|------------|------|--------------------------|
| `server`   | 5000 | Flask web application    |
| `chromadb` | 8000 | ChromaDB                 |

ChromaDB data is persisted in a named volume `chroma-data`.

## License

Apache 2.0 — see the [LICENSE](LICENSE) file.
