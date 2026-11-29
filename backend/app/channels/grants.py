RW = ("SELECT", "INSERT", "UPDATE")

TABLE_GRANTS: dict[str, tuple[str, ...]] = {
    "link_challenge": RW,
    "whatsapp_webhook_delivery": RW,
    "whatsapp_contact": RW,
    "whatsapp_inbound": RW,
    "whatsapp_outbound": RW,
    "whatsapp_status_event": ("SELECT", "INSERT"),
}
