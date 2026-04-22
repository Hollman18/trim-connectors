# google_pubsub

Conector Trim para Google Cloud Pub/Sub usando el cliente oficial `google-cloud-pubsub`.

Semántica runtime relevante:
- `read(mode=pull)` usa `status=partial` cuando Pub/Sub devuelve menos mensajes de los pedidos o ninguno
- `discover()` expone `scope` e `inventory_summary` antes del inventario detallado
- el logging redacta material sensible también cuando `service_account_info` llega como JSON string

Ver también `config.json` para los campos soportados y `docs/connectors/google_pubsub.md` para la documentación completa.
