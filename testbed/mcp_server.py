#!/usr/bin/env python3
"""layered-memory MCP server (roadmap M4, usable from M10, ADR-0030).

Scope and actor come from an access token (schema/027), never from a tool
parameter:
  stdio            token in LM_TOKEN, checked once at start
  streamable-http  bearer token per request (Authorization header), checked
                   on every request, so revocation takes effect at once

  LM_DB      e.g. "dbname=lm_pool"
  LM_TOKEN   (stdio) token issued with scripts/issue_token.py

Examples:
  claude mcp add layered-memory -e LM_DB=dbname=lm_pool -e LM_TOKEN=... -- \\
      ~/.venvs/layered-memory/bin/python testbed/mcp_server.py
  python testbed/mcp_server.py --http --port 8765     # clients send "Authorization: Bearer <token>"

SDK: mcp 2.3.0 (MCPServer, TokenVerifier).
"""

import argparse
import hashlib
import os
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mcp.server.auth.middleware.auth_context import get_access_token  # noqa: E402
from mcp.server.auth.provider import AccessToken  # noqa: E402
from mcp.server.auth.settings import AuthSettings  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402

import mcp_core  # noqa: E402

DSN = os.environ.get("LM_DB", "dbname=lm_pool")
INSTRUCTIONS = """Traceable knowledge pool. Read with typed tools (list_terms, query_claims, answer,
get_provenance, get_history, get_observations) or with recall for agent memory (state cards plus
raw observations by relevance). Every result carries ids: cite version_id / observation_id.
Write only through propose_claim / report_contradiction (with evidence), record_episode and
record_observation (raw data such as lockfiles, into the session's own scope)."""

_sessions: dict = {}
_lock = threading.Lock()


class DbTokenVerifier:
    """Bearer tokens checked against access_tokens (hash only, expiry, revocation)."""

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            actor, scope, caps = mcp_core.authenticate_full(DSN, token)
        except PermissionError:
            return None
        return AccessToken(token=token, client_id=actor, scopes=caps, subject=actor, claims={"lm_scope": scope})


def build(http_url: str | None = None) -> MCPServer:
    if http_url is None:
        return MCPServer("layered-memory", instructions=INSTRUCTIONS)
    auth = AuthSettings(issuer_url=http_url, resource_server_url=http_url, validate_token_resource=False)
    return MCPServer("layered-memory", instructions=INSTRUCTIONS, token_verifier=DbTokenVerifier(), auth=auth)


def session() -> mcp_core.Session:
    """Session of the caller: per HTTP bearer token, or the stdio token."""
    at = get_access_token()
    if at is not None:
        actor, scope = at.subject, (at.claims or {})["lm_scope"]
        key = hashlib.sha256(at.token.encode()).hexdigest()
    else:
        token = os.environ.get("LM_TOKEN")
        if not token:
            raise PermissionError("no access token: set LM_TOKEN (stdio) or send a bearer token (http)")
        key = "stdio"
        actor = scope = None
    with _lock:
        s = _sessions.get(key)
        if s is None:
            s = (mcp_core.Session(DSN, scope, actor, at.scopes or []) if at is not None
                 else mcp_core.Session.from_token(DSN, os.environ["LM_TOKEN"]))
            _sessions[key] = s
    return s


def register_tools(server: MCPServer) -> None:
    @server.tool()
    def list_terms(prefix: str | None = None) -> list[dict]:
        """Ontology terms (optionally only below a prefix, e.g. 'place', 'pkg', 'finding', 'md')."""
        return session().list_terms(prefix)

    @server.tool()
    def query_claims(term: str, subject: str | None = None, conditions: dict | None = None,
                     include_subterms: bool = False, include_contested: bool = True,
                     as_of: str | None = None, limit: int = 200, consistency: str = "auto") -> list[dict]:
        """Typed query of derived claims. term e.g. 'place.population', 'pkg.vulnerable',
        'finding.target'; subject e.g. 'Q1741', 'jinja2@2.10', 'HIF1A'. Every result has
        version_id and read_from; provenance via get_provenance. consistency: auto (default;
        during a recomputation from the last consistent release), live, release."""
        return session().query_claims(term, subject, conditions, include_subterms, include_contested,
                                      as_of, limit, consistency)

    @server.tool()
    def get_provenance(version_id: str) -> dict:
        """Derivation path of a claim version down to the observations (lineages, sources)."""
        return session().get_provenance(version_id)

    @server.tool()
    def get_history(claim_id: str) -> list[dict]:
        """All versions of a claim with status and timestamps."""
        return session().get_history(claim_id)

    @server.tool()
    def get_observations(term: str, subject: str | None = None, lineage: str | None = None,
                         since: str | None = None, until: str | None = None,
                         only_current: bool = True, limit: int = 200) -> list[dict]:
        """Raw data (L0) for a term and entity, e.g. to recompute a claim."""
        return session().get_observations(term, subject, lineage, since, until, only_current, limit)

    @server.tool()
    def recall(question: str, as_of: str | None = None, observed_until: str | None = None,
               k_cards: int = 5, k_observations: int = 10, group_by: str | None = None,
               within: str = "visible", terms: list[str] | None = None) -> dict:
        """Agent memory: the best state cards (all current claims about one subject, with
        version ids) plus the best raw observations for a free-text question (E5: cards
        plus raw retrieval, not cards alone). group_by groups observations by a payload key
        (e.g. 'session'); within='own' searches only the session's own scope; observed_until
        limits raw observations by observation time, as_of is knowledge time; terms limits the
        cards to these terms (e.g. ['md.state'], 'pkg.%' for a prefix)."""
        return session().recall(question, as_of, observed_until, k_cards, k_observations, group_by, within,
                                terms)

    @server.tool()
    def wave_status() -> dict:
        """Is a recomputation (wave) running? Open work in the session's scope."""
        return session().wave_status()

    @server.tool()
    def list_rules() -> list[dict]:
        """Decision rules of the live layer with version (e.g. most_lineages@2)."""
        return session().list_rules()

    @server.tool()
    def answer(term: str, subject: str, conditions: dict | None = None, rule: str | None = None,
               strict: bool = False, consistency: str = "auto") -> list[dict]:
        """Answer with a decision by a named rule (default deriver_primary@1). For contested
        claims all alternatives with lineages; strict=True: no decision if alternatives exist."""
        return session().answer(term, subject, conditions, rule, strict, consistency)

    @server.tool()
    def propose_claim(term: str, subject: str, value: dict, evidence: list[dict],
                      conditions: dict | None = None) -> dict:
        """Propose a claim in the session's scope. evidence (mandatory): [{"kind": "observation" |
        "claim_version", "id": ..., "role": "supports", "locator": {"path": [...], "quote": "..."}}].
        Result: accepted, rejected or needs_review, with the checks."""
        return session().propose_claim(term, subject, value, evidence, conditions)

    @server.tool()
    def report_contradiction(version_id: str, evidence: list[dict], value: dict | None = None,
                             reason: str | None = None) -> dict:
        """Report evidence against a claim version. Checked like a proposal, never changes the
        claim directly; ends in review."""
        return session().report_contradiction(version_id, evidence, value, reason)

    @server.tool()
    def get_proposal(proposal_id: str) -> dict:
        """Status and checks of a proposal of this scope."""
        return session().get_proposal(proposal_id)

    @server.tool()
    def record_episode(task: str, approach: str, result: str, success: bool | None = None) -> dict:
        """After finishing a task: store the episode. All claims read in this session become
        its dependencies (read set)."""
        return session().record_episode(task, approach, result, success)

    @server.tool()
    def record_observation(term: str, source: str, content: str, ref: str | None = None,
                           observed_at: str | None = None) -> dict:
        """Record raw data into the session's own scope (never public), e.g. a lockfile from CI:
        term 'dep.lockfile', source = path in the repository ('composer.lock', 'web/package-lock.json'),
        content = the file's text, ref = commit. Parsed and checked on the server; a new version
        supersedes the previous one and the dependent claims are recomputed."""
        return session().record_observation(term, source, content, ref, observed_at)

    @server.tool()
    def list_affected_episodes(include_acknowledged: bool = False) -> list[dict]:
        """Episodes of this scope whose read claims have changed or been retracted since."""
        return session().list_affected_episodes(include_acknowledged)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--http", action="store_true", help="streamable HTTP with bearer tokens instead of stdio")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args(argv)
    if args.http:
        url = f"http://{args.host}:{args.port}/mcp"
        server = build(url)
        register_tools(server)
        server.run("streamable-http", host=args.host, port=args.port)
    else:
        if not os.environ.get("LM_TOKEN"):
            sys.exit("LM_TOKEN is not set (issue one with scripts/issue_token.py)")
        mcp_core.authenticate(DSN, os.environ["LM_TOKEN"])  # fail fast on a bad token
        server = build()
        register_tools(server)
        server.run("stdio")


if __name__ == "__main__":
    main()
