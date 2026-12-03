up:      ; docker compose up -d --build
down:    ; docker compose down
schema:  ; docker compose exec -T postgres psql -U discovery -d discovery -f /docker-entrypoint-initdb.d/001_schema.sql
test:    ; docker compose exec -T api pytest -q
logs:    ; docker compose logs -f worker