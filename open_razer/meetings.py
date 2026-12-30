"""The next event in the calendars of this Mac, for the countdown on the keyboard."""

AHEAD = 900  # seconds before a meeting when the countdown starts
_EVENT, _FULL_ACCESS, _CANCELED = 0, 3, 3
_store = None


def _event_kit():
    import objc
    objc.registerMetaDataForSelector(b"EKEventStore", b"requestFullAccessToEventsWithCompletion:", {
        "arguments": {2: {"callable": {"retval": {"type": b"v"}, "arguments": {
            0: {"type": b"^v"}, 1: {"type": b"Z"}, 2: {"type": b"@"}}}}}})
    objc.loadBundle("EventKit", {}, "/System/Library/Frameworks/EventKit.framework", scan_classes=False)
    return objc.lookUpClass("EKEventStore")


def _get_store():
    global _store
    if _store is None:
        _store = _event_kit().alloc().init()
    return _store


def allowed() -> bool:
    return _event_kit().authorizationStatusForEntityType_(_EVENT) == _FULL_ACCESS


def ask(answered):
    """Let macOS ask the user. `answered(granted)` is called on another thread."""
    _get_store().requestFullAccessToEventsWithCompletion_(lambda granted, _error: answered(bool(granted)))


def next_start(now):
    """When the next meeting starts, if that is soon. Nothing else about it is used."""
    from Foundation import NSDate
    if not allowed():
        return None
    store = _get_store()
    predicate = store.predicateForEventsWithStartDate_endDate_calendars_(
        NSDate.dateWithTimeIntervalSince1970_(now), NSDate.dateWithTimeIntervalSince1970_(now + AHEAD), None)
    starts = [event.startDate().timeIntervalSince1970() for event in store.eventsMatchingPredicate_(predicate) or []
              if not event.isAllDay() and event.status() != _CANCELED]
    return min((start for start in starts if start > now), default=None)
