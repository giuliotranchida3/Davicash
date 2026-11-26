"""Genera docs/API.md dall'OpenAPI reale: python -m davicash.api.docs > docs/API.md"""

from davicash.api.main import app


def main() -> str:
    spec = app.openapi()
    out = [
        "# DAVICASH – Documentazione API",
        "",
        "Generata automaticamente dall'applicazione (OpenAPI). Tutti gli endpoint, tranne `/health` e `/auth/login`, richiedono",
        "`Authorization: Bearer <token>` quando l'autenticazione è attiva (produzione). Il WebSocket `/ws` accetta `?token=`.",
        "",
    ]
    for path, ops in sorted(spec["paths"].items()):
        for method, op in ops.items():
            params = ", ".join(
                f"`{p['name']}`" + ("*" if p.get("required") else "")
                for p in op.get("parameters", [])
                if p["name"] not in ("token", "authorization", "x-dashboard-token")
            )
            body = ""
            rb = (
                op.get("requestBody", {})
                .get("content", {})
                .get("application/json", {})
                .get("schema", {})
            )
            if rb:
                ref = rb.get("$ref", "").split("/")[-1]
                props = spec["components"]["schemas"].get(ref, rb).get("properties", {})
                body = (
                    " · corpo: " + ", ".join(f"`{k}`" for k in props) if props else " · corpo JSON"
                )
            out.append(
                f"- **{method.upper()} `{path}`** — {op.get('summary', '')}"
                + (f" · parametri: {params}" if params else "")
                + body
            )
    out += [
        "",
        "`*` = obbligatorio. WebSocket: `GET /ws` (eventi `feed`, `analysis`, `signal`).",
        "",
    ]
    return "\n".join(out)


if __name__ == "__main__":
    print(main())
