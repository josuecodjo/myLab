up:     ; docker compose up -d --build
break:  ; curl -s -X POST "localhost:8081/admin/fault?enabled=true"; echo
fix:    ; curl -s -X POST "localhost:8081/admin/fault?enabled=false"; echo
down:   ; docker compose down -v
.PHONY: up break fix down
