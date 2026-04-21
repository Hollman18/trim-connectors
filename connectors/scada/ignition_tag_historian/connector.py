from __future__ import annotations

from connectors.scada.ignition.connector import IgnitionConnector


class IgnitionTagHistorianConnector(IgnitionConnector):
    """Historian-focused alias of the generic Ignition HTTP/Web Dev connector.

    Covered integration surface:
    - Ignition gateways exposing Web Dev or another custom HTTP endpoint.
    - Current reads via wrapped system.tag.readBlocking.
    - Discovery via wrapped system.tag.browse.
    - Historian reads via wrapped system.tag.queryTagHistory.

    Explicitly not covered directly:
    - Native in-process Ignition module SDK integrations.
    - Direct JDBC queries against Ignition's historian database schema.
    - SQL Bridge/transaction group authoring or gateway administration APIs.
    """

    connector_id = "ignition_tag_historian"
