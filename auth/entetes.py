"""
auth/entetes.py
===============
En-têtes de sécurité de toutes les réponses (securite, AUDIT S2) :

- Content-Security-Policy : scripts du site seulement, plus les trois
  scripts en ligne des gabarits (carte d'imports, liens de mode, anciennes
  URL), autorisés par un nonce tiré à chaque requête
  (`request.state.csp_nonce`). Styles : ceux du site et de Google Fonts,
  plus les attributs style= (gabarits et JS) : 'unsafe-inline' pour les
  styles seulement, jamais pour les scripts. Aucune page ne se laisse
  encadrer (frame-ancestors 'none') ; l'aperçu de la lettre est un srcdoc,
  qui hérite de cette politique.
- X-Frame-Options: DENY (navigateurs anciens), X-Content-Type-Options:
  nosniff, Referrer-Policy: same-origin (le Referer reste envoyé au
  Chasseur, pour le contrôle d'origine, jamais aux sites des offres).

/docs (Swagger, sessions et CHASSEUR_DEV seulement) charge ses scripts
depuis cdn.jsdelivr.net, avec un script en ligne : politique à part.
"""

import secrets

CSP = ("default-src 'self'; script-src 'self' 'nonce-{nonce}'; "
       "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src 'self' https://fonts.gstatic.com; img-src 'self' data: blob:; connect-src 'self'; "
       "frame-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
CSP_DOCS = ("default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "style-src 'self' https://cdn.jsdelivr.net; img-src 'self' data: https://fastapi.tiangolo.com; "
            "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
CHEMINS_DOCS = ("/docs",)


def entetes(nonce: str, chemin: str) -> list[tuple[bytes, bytes]]:
    csp = CSP_DOCS if chemin in CHEMINS_DOCS else CSP.format(nonce=nonce)
    return [(b"content-security-policy", csp.encode()),
            (b"x-frame-options", b"DENY"),
            (b"x-content-type-options", b"nosniff"),
            (b"referrer-policy", b"same-origin")]


class EntetesSecurite:
    """Middleware ASGI : nonce dans scope["state"], en-têtes sur la réponse
    (ceux qu'une route aurait déjà posés sont gardés)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        nonce = secrets.token_urlsafe(16)
        scope.setdefault("state", {})["csp_nonce"] = nonce
        ajout = entetes(nonce, scope["path"])

        async def envoyer(message):
            if message["type"] == "http.response.start":
                presents = {k.lower() for k, _ in message.get("headers", [])}
                message["headers"] = list(message.get("headers", [])) + [
                    (k, v) for k, v in ajout if k not in presents]
            await send(message)

        return await self.app(scope, receive, envoyer)
