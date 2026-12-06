import copy
import datetime as dt
from zoneinfo import ZoneInfo

import requests

import sync

MOSCOW = ZoneInfo("Europe/Moscow")

GROUPS = {
    "items": [
        {"uid_org": "org-1", "edu_group": [{"uid_edu_group": "group-1"}]}
    ]
}


class FakeResponse:
    def __init__(self, payload=None, content_type="application/json", status_code=200):
        self.payload = payload
        self.status_code = status_code
        self.headers = {"Content-Type": content_type}

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(response=self)


def install_site(monkeypatch, schedule=None, mode="json"):
    captcha = FakeResponse("<html>captcha</html>", "text/html")

    def post(url, **kwargs):
        if mode == "captcha_login":
            return captcha
        if mode == "bad_credentials":
            return FakeResponse(status_code=401)
        return FakeResponse({"access_token": "token"})

    def get(url, **kwargs):
        if "student-groups" in url:
            return FakeResponse(GROUPS)
        if mode == "captcha_schedule":
            return captcha
        return FakeResponse(schedule)

    monkeypatch.setattr(sync.requests, "post", post)
    monkeypatch.setattr(sync.requests, "get", get)


def make_disc(start, uid_disc="d1", name="Math", room="101", lecturer="Ivanov",
              lesson_type="Lecture", uid_status="s1", uid_room="r1",
              uid_type="t1", uid_lecturer="l1"):
    end = start + dt.timedelta(minutes=90)
    return {
        "disc": name,
        "room": room,
        "lecturer": lecturer,
        "type": lesson_type,
        "start_date": start.strftime("%Y-%m-%dT%H:%M:%S"),
        "end_date": end.strftime("%Y-%m-%dT%H:%M:%S"),
        "uid_disc": uid_disc,
        "uid_status": uid_status,
        "uid_room": uid_room,
        "uid_type": uid_type,
        "uid_lecturer": uid_lecturer,
    }


def make_schedule(*discs):
    if not discs:
        return {"days": []}
    return {"days": [{"discs": list(discs)}]}


def tomorrow_at(hour=10):
    day = dt.datetime.now(tz=MOSCOW) + dt.timedelta(days=1)
    return day.replace(hour=hour, minute=0, second=0, microsecond=0, tzinfo=None)


def event_start(event):
    start = event["start"]
    if "dateTime" in start:
        return dt.datetime.fromisoformat(start["dateTime"])
    return dt.datetime.fromisoformat(start["date"]).replace(tzinfo=MOSCOW)


class FakeRequest:
    def __init__(self, calendar, operation, kwargs):
        self.calendar = calendar
        self.operation = operation
        self.kwargs = kwargs

    def execute(self):
        return self.calendar.apply(self.operation, self.kwargs)


class FakeBatch:
    def __init__(self, calendar):
        self.calendar = calendar
        self.items = []

    def add(self, request, callback=None):
        self.items.append((request, callback))

    def execute(self):
        self.calendar.batches.append(len(self.items))
        for request, callback in self.items:
            try:
                request.execute()
                error = None
            except Exception as e:
                error = e
            if callback is not None:
                callback("id", {}, error)


class FakeEvents:
    def __init__(self, calendar):
        self.calendar = calendar

    def list(self, **kwargs):
        return FakeRequest(self.calendar, "list", kwargs)

    def insert(self, **kwargs):
        return FakeRequest(self.calendar, "insert", kwargs)

    def patch(self, **kwargs):
        return FakeRequest(self.calendar, "patch", kwargs)

    def delete(self, **kwargs):
        return FakeRequest(self.calendar, "delete", kwargs)


class FakeCalendar:
    def __init__(self, page_size=1000):
        self.events_by_id = {}
        self.operations = []
        self.batches = []
        self.failures = {}
        self.page_size = page_size
        self.counter = 0

    def events(self):
        return FakeEvents(self)

    def new_batch_http_request(self):
        return FakeBatch(self)

    def add_event(self, body):
        self.counter += 1
        event_id = f"e{self.counter}"
        self.events_by_id[event_id] = dict(copy.deepcopy(body), id=event_id)
        return event_id

    def kinds(self):
        return [operation[0] for operation in self.operations]

    def apply(self, operation, kwargs):
        failure = self.failures.get(operation)
        if isinstance(failure, list):
            if failure:
                raise failure.pop(0)
        elif failure is not None:
            raise failure

        if operation == "list":
            items = list(self.events_by_id.values())
            if "timeMin" in kwargs:
                low = dt.datetime.fromisoformat(kwargs["timeMin"])
                high = dt.datetime.fromisoformat(kwargs["timeMax"])
                items = [e for e in items if low <= event_start(e) < high]
            items.sort(key=event_start)
            offset = int(kwargs.get("pageToken") or 0)
            page = items[offset:offset + self.page_size]
            result = {"items": copy.deepcopy(page)}
            if offset + self.page_size < len(items):
                result["nextPageToken"] = str(offset + self.page_size)
            return result

        if operation == "insert":
            self.operations.append(("insert", kwargs["body"]))
            self.add_event(kwargs["body"])
            return {}

        if operation == "patch":
            self.operations.append(("patch", kwargs["eventId"]))
            self.events_by_id[kwargs["eventId"]].update(copy.deepcopy(kwargs["body"]))
            return {}

        if operation == "delete":
            self.operations.append(("delete", kwargs["eventId"]))
            self.events_by_id.pop(kwargs["eventId"])
            return {}

        raise AssertionError(operation)
