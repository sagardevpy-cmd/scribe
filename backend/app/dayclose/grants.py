RW = ("SELECT", "INSERT", "UPDATE")
RI = ("SELECT", "INSERT")

TABLE_GRANTS: dict[str, tuple[str, ...]] = {
    "day_close_snapshot": RI,
    "day_close_exception": RI,
    "lot_carry": RI,
    "lot_closure": RI,
    "notification": RW,
    "user_preference": RW,
    "amendment_link": RI,
    "party_merge": RI,
}
