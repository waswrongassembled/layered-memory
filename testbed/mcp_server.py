#!/usr/bin/env python3
"""Minimaler MCP-Server für das Testbed (Roadmap M4), Transport stdio.

Scope und Akteur kommen aus der Umgebung (Stellvertreter für die
Authentifizierung der Sitzung), nie aus Werkzeugparametern:
  LM_DB     z. B. "dbname=lm_testbed"
  LM_SCOPE  UUID des Scopes der Sitzung (Standard: Testbed-Projekt)
  LM_ACTOR  UUID des Akteurs (Standard: testbed-agent)

Einbinden z. B. in Claude Code:
  claude mcp add layered-memory -- ~/.venvs/layered-memory/bin/python testbed/mcp_server.py
SDK: mcp 2.3.0 (MCPServer, Review C14).
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mcp.server.mcpserver import MCPServer  # noqa: E402

import mcp_core  # noqa: E402

PROJECT_SCOPE = "00000000-0000-0000-0000-0000000000c3"
AGENT_ACTOR = "00000000-0000-0000-0001-000000000002"

server = MCPServer("layered-memory")
_session = None


def session():
    global _session
    if _session is None:
        _session = mcp_core.Session(os.environ.get("LM_DB", "dbname=lm_testbed"),
                                    os.environ.get("LM_SCOPE", PROJECT_SCOPE),
                                    os.environ.get("LM_ACTOR", AGENT_ACTOR))
    return _session


@server.tool()
def list_terms(prefix: str | None = None) -> list[dict]:
    """Begriffe der Ontologie (optional nur unter einem Präfix, z. B. 'place')."""
    return session().list_terms(prefix)


@server.tool()
def query_claims(term: str, subject: str | None = None, conditions: dict | None = None,
                 include_subterms: bool = False, include_contested: bool = True,
                 as_of: str | None = None, limit: int = 200, consistency: str = "auto") -> list[dict]:
    """Typisierte Abfrage abgeleiteter Aussagen. term z. B. 'place.population',
    subject z. B. 'Q1741' (Wien), conditions z. B. {"point_in_time": "2024"}.
    Jede Antwort enthält version_id und read_from; Herkunft über get_provenance.
    consistency: auto (Standard; während einer Neuberechnung aus dem letzten
    konsistenten Release), live (aktueller, evtl. halbfertiger Stand), release."""
    return session().query_claims(term, subject, conditions, include_subterms, include_contested,
                                  as_of, limit, consistency)


@server.tool()
def get_provenance(version_id: str) -> dict:
    """Ableitungspfad einer Aussageversion bis zu den Beobachtungen (Revisions-IDs, Linien)."""
    return session().get_provenance(version_id)


@server.tool()
def get_history(claim_id: str) -> list[dict]:
    """Alle Versionen einer Aussage mit Status und Zeitpunkten."""
    return session().get_history(claim_id)


@server.tool()
def get_observations(term: str, subject: str | None = None, lineage: str | None = None,
                     since: str | None = None, until: str | None = None,
                     only_current: bool = True, limit: int = 200) -> list[dict]:
    """Rohdaten (L0) zu Begriff und Entität, z. B. zum Nachrechnen."""
    return session().get_observations(term, subject, lineage, since, until, only_current, limit)


@server.tool()
def wave_status() -> dict:
    """Läuft gerade eine Neuberechnung (Welle)? Zahlen offener Arbeit im eigenen Scope."""
    return session().wave_status()


@server.tool()
def list_rules() -> list[dict]:
    """Entscheidungsregeln der Live-Schicht mit Version (z. B. most_lineages@2)."""
    return session().list_rules()


@server.tool()
def answer(term: str, subject: str, conditions: dict | None = None, rule: str | None = None,
           strict: bool = False, consistency: str = "auto") -> list[dict]:
    """Antwort mit Entscheidung nach benannter Regel (Standard deriver_primary@1).
    Bei umstrittenen Aussagen alle Alternativen mit Linien; strict=True → keine
    Entscheidung, wenn es Alternativen gibt. Die Regel steht in der Antwort."""
    return session().answer(term, subject, conditions, rule, strict, consistency)


@server.tool()
def record_episode(task: str, approach: str, result: str, success: bool | None = None) -> dict:
    """Nach Abschluss einer Aufgabe: Episode speichern. Alle in dieser Sitzung
    gelesenen Aussagen werden als Abhängigkeiten übernommen (Read-Set)."""
    return session().record_episode(task, approach, result, success)


@server.tool()
def list_affected_episodes(include_acknowledged: bool = False) -> list[dict]:
    """Episoden dieses Scopes, deren gelesene Aussagen sich inzwischen geändert haben
    oder zurückgezogen wurden."""
    return session().list_affected_episodes(include_acknowledged)


if __name__ == "__main__":
    server.run("stdio")
