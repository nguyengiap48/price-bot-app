# web — giao diện React của Price Bot

- `npm run dev` — chạy Vite ở cổng 5173, `/api` được chuyển tiếp tới `http://localhost:8080` (chạy API bằng `python -m app.api`).
- `npm test` — Vitest; `npm run lint` — oxlint; `npm run build` — build ra `dist/`.
- `npm run gen:api` — sinh `src/lib/api-types.ts` từ `../openapi.json` (chạy lại sau khi đổi API và `python scripts/export_openapi.py`).
- Image production: `Dockerfile` (build bằng Node → phục vụ bằng nginx cổng 8080, xem `nginx.conf`).
